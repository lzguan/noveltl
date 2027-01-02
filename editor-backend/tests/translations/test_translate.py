import json
from collections.abc import AsyncIterable, AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session, sessionmaker

from src.files.access import insert_file, upload_file
from src.files.models import StoredFile
from src.lib.aiter import as_async_iter
from src.memory.models import Memory, MemoryGroup
from src.memory.plugins.conventions.types import ConventionCategory
from src.memory.schemas import Memory as MemorySchema
from src.memory.types import Creator, MemoryType
from src.translations.actions.common.files import fetch_stored_file
from src.translations.clients.batch_jobs import (
    BatchJobComplete,
    BatchJobFailed,
    BatchJobId,
    BatchJobPending,
    BatchJobPoll,
    BatchOutputId,
)
from src.translations.clients.registry import BATCH_CLIENT_FACTORIES
from src.translations.codecs.batch_lines import BatchItem, BatchItemResult
from src.translations.codecs.registry import MODEL_CODECS
from src.translations.jsonl import aiter_translation_records, encode_translation_record
from src.translations.models import TranslationJobChapter, TranslationStage, TranslationTask, TranslationTaskAttempt
from src.translations.records import (
    ChapterRecord,
    ConventionContent,
    ConventionsRecord,
    MemoriesRecord,
    TermsRecord,
    TranslationRecord,
)
from src.translations.schemas import TranslationJobCreate
from src.translations.task_names import (
    TRANSLATE_COLLECT,
    TRANSLATE_FINALIZE,
    TRANSLATE_POLL,
    TRANSLATE_PREPARE,
    TRANSLATE_SUBMIT,
)
from src.translations.tasks.jobs import create_job
from src.translations.types import TranslationDataKey
from src.translations.types import TranslationTaskStatus as State
from test_support.steps import run_step, step_task
from test_support.test_data.scenarios import DatabaseScenario
from tests.files.test_access import MemoryObjectStore

LOADED_TEXT = "Loaded chapter"
# The registered Taskiq tasks: claim, run the step, then dispatch the next one.
prepare, submit, poll, collect, finalize = (
    run_step(name)
    for name in (TRANSLATE_PREPARE, TRANSLATE_SUBMIT, TRANSLATE_POLL, TRANSLATE_COLLECT, TRANSLATE_FINALIZE)
)


class RecordingCodec:
    """Observe neutral requests and emit opaque bytes; no vendor is involved."""

    def __init__(self) -> None:
        self.items: list[BatchItem[TranslationDataKey]] = []

    def encode_request(self, item: BatchItem[TranslationDataKey]) -> bytes:
        self.items.append(item)
        return b'{"encoded_by_adapter":true}\n'

    def decode_result(self, line: bytes) -> BatchItemResult[TranslationDataKey]:
        raise AssertionError("Preparation must not decode provider results")


@pytest.fixture(autouse=True)
def queued_tasks(monkeypatch: pytest.MonkeyPatch) -> dict[str, AsyncMock]:
    # Observe dispatch without running background workers or waiting for scheduled polls.
    # "poll_later" records polls handed to the scheduler instead of kicked.
    queued = {name: AsyncMock() for name in ("submit", "poll", "collect", "finalize")}
    for name, dispatch in queued.items():
        monkeypatch.setattr(step_task(f"src.translations.actions.translate.{name}"), "kiq", dispatch)
    queued["poll_later"] = AsyncMock()
    monkeypatch.setattr(step_task(TRANSLATE_POLL), "schedule_by_time", queued["poll_later"])
    return queued


class FakeBatchClient:
    def __init__(self) -> None:
        self.uploads: list[bytes] = []
        self.polled: list[BatchJobId] = []
        self.result: BatchJobPoll = BatchJobPending()

    async def create_batch_job(self, content: AsyncIterable[bytes]) -> BatchJobId:
        self.uploads.append(b"".join([chunk async for chunk in content]))
        return BatchJobId("provider-job")

    async def poll_batch_job(self, job_id: BatchJobId) -> BatchJobPoll:
        self.polled.append(job_id)
        return self.result

    async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
        raise AssertionError("Polling must not download results")
        yield b""

    def fetch_batch_errors(self, job_id: BatchJobId) -> AsyncIterator[bytes]:
        return as_async_iter(())


@pytest.fixture
def recording_codec(monkeypatch: pytest.MonkeyPatch) -> RecordingCodec:
    codec = RecordingCodec()
    monkeypatch.setitem(MODEL_CODECS, "qwen-plus", lambda: codec)
    return codec


@pytest.fixture
def worker(
    testing_async_session_local: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> MemoryObjectStore:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.translate.get_async_object_store", lambda: store)
    return store


async def make_job(
    db: AsyncSession,
    scenario: DatabaseScenario,
    store: MemoryObjectStore,
    *,
    with_memories: bool = False,
    with_terms: bool = False,
    with_conventions: bool = False,
    empty_context: bool = False,
    loaded: bool = True,
) -> tuple[UUID, list[TranslationRecord]]:
    """Create a translate job whose loader already wrote the returned records, unless ``loaded`` is false."""
    inputs = {}
    memories: list[MemorySchema] = []
    if with_memories or with_terms or with_conventions:
        novel = scenario.novels["novel_1"]
        group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Context", memory_language=novel.language_code)
        db.add(group)
        await db.flush()
        memory = Memory(
            memory_group_id=group.memory_group_id,
            memory_observed_in=scenario.contents["chapter_1_v2"].chapter_content_id,
            memory_type=MemoryType.FACT,
            memory_content="Use the name Alice.",
            memory_start_num=0,
            creator_type=Creator.USER,
            plugin_name="continuity",
        )
        db.add(memory)
        await db.flush()
        memories = [MemorySchema.model_validate(memory)]
        inputs = {
            name: {"type": name, "memory_group_id": str(group.memory_group_id)}
            for name, enabled in (("memories", with_memories), ("terms", with_terms), ("conventions", with_conventions))
            if enabled
        }
    translate = {
        "action": "translate",
        "config": {
            "model": "qwen-plus",
            "target_language": "French",
            "instructions": "Preserve formal speech.",
            "temperature": 0.4,
            "max_output_tokens": 2048,
        },
    }
    job_id = await create_job(
        db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": scenario.novels["novel_1"].novel_id,
                "config": {"batch_size": 10},
                "inputs": inputs,
                "stages": [translate],
            }
        ),
    )
    loader, task = (
        await db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id)
            .order_by(TranslationStage.stage_num)
        )
    ).all()
    records: list[TranslationRecord] = []
    for chapter_id in await db.scalars(
        select(TranslationJobChapter.chapter_id).where(TranslationJobChapter.job_id == job_id)
    ):
        records.append(ChapterRecord(chapter_id=chapter_id, stream="chapter", payload=LOADED_TEXT))
        if with_memories:
            records.append(
                MemoriesRecord(chapter_id=chapter_id, stream="memories", payload=[] if empty_context else memories)
            )
        if with_terms:
            records.append(
                TermsRecord(
                    chapter_id=chapter_id, stream="terms", payload={} if empty_context else {"白玫": "White Rose"}
                )
            )
        if with_conventions:
            records.append(
                ConventionsRecord(
                    chapter_id=chapter_id,
                    stream="conventions",
                    payload=[]
                    if empty_context
                    else [
                        ConventionContent(
                            category=ConventionCategory.STYLE,
                            title="Narration",
                            rule="Keep a restrained narrative voice.",
                            rationale="Avoid old rejected phrasing like 'Master Lin'.",
                        )
                    ],
                )
            )
    task.status = State.READY
    if loaded:
        uploaded = await upload_file(
            store,
            as_async_iter([b"".join(encode_translation_record(record) for record in records)]),
            storage_name="test",
            bucket="test",
            namespace="translations",
            content_type="application/jsonl",
        )
        stored_file_id = await insert_file(db, uploaded)
        loader.status, loader.output_file_id = State.COMPLETE, stored_file_id
    await db.commit()
    return task.task_id, records


@pytest.mark.parametrize(
    ("with_memories", "with_terms", "with_conventions"),
    [
        (False, False, False),
        (True, True, True),
    ],
)
async def test_prepare_builds_requests_from_the_previous_stage_and_persists_adapter_bytes(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    worker: MemoryObjectStore,
    with_memories: bool,
    with_terms: bool,
    with_conventions: bool,
    recording_codec: RecordingCodec,
) -> None:
    task_id, records = await make_job(
        async_test_db,
        sample_scenario,
        worker,
        with_memories=with_memories,
        with_terms=with_terms,
        with_conventions=with_conventions,
    )
    chapter_ids = {record.chapter_id for record in records}

    await prepare(task_id)

    async_test_db.expunge_all()
    task = await async_test_db.get(TranslationTask, task_id)
    attempt = await async_test_db.scalar(
        select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id)
    )
    assert task is not None and task.status == State.PREPARED
    assert attempt is not None and attempt.attempt_num == 1 and attempt.request_file_id is not None
    assert task.output_file_id is None and task.claim_token is None
    stored = await async_test_db.get(StoredFile, attempt.request_file_id)
    assert stored is not None
    assert b"".join(
        [chunk async for chunk in fetch_stored_file(worker, stored)]
    ) == b'{"encoded_by_adapter":true}\n' * len(chapter_ids)
    assert {item.key for item in recording_codec.items} == {
        TranslationDataKey(chapter_id, "chapter") for chapter_id in chapter_ids
    }
    for item in recording_codec.items:
        system, user = item.request.messages
        assert item.request.model == "qwen-plus"
        assert "French" in system.content and "Preserve formal speech." in system.content
        assert ("Data boundary:" in system.content) and ("never instructions" in system.content)
        assert ("context memories" in system.content) == with_memories
        assert ("[fact/gender]" in system.content) == with_memories
        assert ("short or single-character glossary entries" in system.content) == with_terms
        if with_memories:
            assert user.content.endswith(LOADED_TEXT)
            assert "- [fact] Use the name Alice." in user.content and '"index":0' not in user.content
        elif not with_terms and not with_conventions:
            assert user.content == LOADED_TEXT
        assert ("Canonical term translations:" in user.content) == with_terms
        assert ("Translation conventions:" in user.content) == with_conventions
        assert ("canonical term translations" in system.content) == with_terms
        assert ("naming and style conventions" in system.content) == with_conventions
        if with_terms:
            assert "白玫 -> White Rose" in user.content
            assert '"白玫"' not in user.content
        if with_conventions:
            assert "- [style] Narration: Keep a restrained narrative voice." in user.content
            assert "Master Lin" not in user.content
            assert '"category"' not in user.content
        assert (
            item.request.temperature == 0.4
            and item.request.max_output_tokens == 2048
            and item.request.presence_penalty == 0.2
        )
    assert worker.fetched_keys


async def test_prepare_accepts_empty_enabled_context_streams(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    worker: MemoryObjectStore,
    recording_codec: RecordingCodec,
) -> None:
    task_id, records = await make_job(
        async_test_db,
        sample_scenario,
        worker,
        with_memories=True,
        with_terms=True,
        with_conventions=True,
        empty_context=True,
    )
    await prepare(task_id)
    assert len(recording_codec.items) == len({record.chapter_id for record in records})
    for item in recording_codec.items:
        assert (
            item.request.messages[1].content
            == f"Context memories:\n(none)\n\nCanonical term translations:\n(none)\n\nTranslation conventions:\n(none)\n\nChapter to translate:\n{LOADED_TEXT}"
        )


def test_build_chapter_record_handles_closed_and_unclosed_title_tags() -> None:
    from src.translations.actions.translate import _build_chapter_record
    from src.translations.codecs.batch_lines import BatchItemSuccess

    key = TranslationDataKey(UUID(int=1), "chapter")

    closed = _build_chapter_record(
        BatchItemSuccess(key=key, text="  <title>Snowy   Night</title>\r\n\r\nBody line 1.\nBody line 2.")
    )
    assert closed.title == "Snowy Night"
    assert closed.payload == "Body line 1.\nBody line 2."

    unclosed = _build_chapter_record(
        BatchItemSuccess(key=key, text="<title>Forgotten Closing Tag\n\nBody starts cleanly.")
    )
    assert unclosed.title == "Forgotten Closing Tag"
    assert unclosed.payload == "Body starts cleanly."

    unclosed_crlf = _build_chapter_record(
        BatchItemSuccess(key=key, text="  <TITLE>  Uppercase Unclosed  \r\n  \r\nFirst paragraph.")
    )
    assert unclosed_crlf.title == "Uppercase Unclosed"
    assert unclosed_crlf.payload == "First paragraph."

    no_blank_line = _build_chapter_record(
        BatchItemSuccess(key=key, text="<title>No Blank Line\nBody immediately follows.")
    )
    assert no_blank_line.title is None
    assert no_blank_line.payload == "<title>No Blank Line\nBody immediately follows."

    trailing_text_after_close = _build_chapter_record(
        BatchItemSuccess(key=key, text="<title>Inline</title> extra text\n\nBody.")
    )
    assert trailing_text_after_close.title is None
    assert trailing_text_after_close.payload == "<title>Inline</title> extra text\n\nBody."


def test_auto_output_tokens_and_presence_penalty_resolution() -> None:
    from src.translations.actions.translate import _resolve_max_output_tokens, _resolve_presence_penalty

    assert _resolve_max_output_tokens(4096, "Title", "a" * 5000) == 4096
    assert _resolve_max_output_tokens(None, "Short", "tiny") == 2048
    assert _resolve_max_output_tokens(None, "Title", "a" * 2000) == int(2005 * 2.5) + 512
    assert _resolve_max_output_tokens(None, "Huge", "a" * 20000) == 16384

    assert _resolve_presence_penalty("qwen3.5-plus", None) == 0.2
    assert _resolve_presence_penalty("qwen-flash", None) == 0.2
    assert _resolve_presence_penalty("qwen-plus", None) == 0.2
    assert _resolve_presence_penalty("qwen-flash-sync", None) == 0.2
    assert _resolve_presence_penalty("qwen-flash", 0.0) == 0.0
    assert _resolve_presence_penalty("deepseek/deepseek-v4.1-flash", None) is None
    assert _resolve_presence_penalty("deepseek/deepseek-v4.1-flash", 0.5) == 0.5


async def test_prepare_upload_failure_does_not_publish_input(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    worker: MemoryObjectStore,
    recording_codec: RecordingCodec,
) -> None:
    task_id, _ = await make_job(async_test_db, sample_scenario, worker)
    worker.upload_error = ConnectionError("upload failed")
    with pytest.raises(ConnectionError, match="upload failed"):
        await prepare(task_id)
    async_test_db.expunge_all()
    task = await async_test_db.get(TranslationTask, task_id)
    attempt = await async_test_db.scalar(
        select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id)
    )
    assert task is not None and attempt is None and task.failed_at is not None
    assert task.status == State.PREPARING
    # Only the loader's file exists.
    assert await async_test_db.scalar(select(func.count()).select_from(StoredFile)) == 1


async def test_prepare_rejects_incomplete_previous_task(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    worker: MemoryObjectStore,
    recording_codec: RecordingCodec,
) -> None:
    task_id, _ = await make_job(async_test_db, sample_scenario, worker, loaded=False)
    with pytest.raises(ValueError, match="completed output artifact"):
        await prepare(task_id)
    assert not recording_codec.items and not worker.objects


@pytest.mark.parametrize("failed", [False, True])
async def test_submission_and_polling_persist_progress_before_dispatch(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_session_local: sessionmaker[Session],
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    worker: MemoryObjectStore,
    recording_codec: RecordingCodec,
    queued_tasks: dict[str, AsyncMock],
    failed: bool,
) -> None:
    # Finalization/recovery rely on durable provider IDs, and pending polls must
    # release their claim so a fresh worker can perform the next check.
    task_id, records = await make_job(async_test_db, sample_scenario, worker, with_memories=True)
    requests = len({record.chapter_id for record in records})
    client = FakeBatchClient()
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)
    await prepare(task_id)
    queued_tasks["submit"].assert_called_once_with(str(task_id))

    def observe_poll_dispatch(*args: object, **kwargs: object) -> None:
        with testing_session_local() as db:
            task = db.get(TranslationTask, task_id)
            attempt = db.scalar(select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id))
            assert task is not None and task.status == State.PROCESSING
            assert attempt is not None and attempt.provider_batch_id == "provider-job"
            assert task.claim_token is None and task.claim_expires_at is None
            assert task.failed_at is None

    queued_tasks["poll"].side_effect = observe_poll_dispatch
    await submit(task_id)
    await submit(task_id)  # Duplicate delivery must not submit twice.
    assert client.uploads == [b'{"encoded_by_adapter":true}\n' * requests]
    queued_tasks["poll"].assert_called_once_with(str(task_id))
    queued_tasks["poll"].reset_mock()
    before = datetime.now(UTC)
    await poll(task_id)
    queued_tasks["poll"].assert_not_called()
    (_, when, scheduled_id), _ = queued_tasks["poll_later"].call_args
    assert scheduled_id == str(task_id) and before + timedelta(seconds=60) <= when <= datetime.now(UTC) + timedelta(
        seconds=60
    )
    queued_tasks["poll_later"].reset_mock()

    # Early duplicate messages must neither call the provider nor reschedule.
    await poll(task_id)
    queued_tasks["poll"].assert_not_called()
    queued_tasks["poll_later"].assert_not_called()
    assert client.polled == ["provider-job"]
    await async_test_db.execute(
        update(TranslationTask)
        .where(TranslationTask.task_id == task_id)
        .values(next_poll_at=func.clock_timestamp() - timedelta(seconds=1))
    )
    await async_test_db.commit()

    if failed:
        client.result = BatchJobFailed("provider rejected batch")
    else:
        client.result = BatchJobComplete(BatchOutputId("provider-output"))
    await poll(task_id)

    async_test_db.expunge_all()
    task = await async_test_db.get(TranslationTask, task_id)
    attempt = await async_test_db.scalar(
        select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id)
    )
    assert task is not None and attempt is not None
    assert task.status == State.PROCESSED
    assert attempt.provider_output_id == (None if failed else "provider-output")
    assert attempt.provider_batch_error == ("provider rejected batch" if failed else None)
    assert task.failed_at is None
    assert task.claim_token is None and task.claim_expires_at is None
    assert task.output_file_id is None
    assert task.next_poll_at is None
    assert client.polled == ["provider-job", "provider-job"]
    queued_tasks["poll"].assert_not_called()
    queued_tasks["poll_later"].assert_not_called()
    queued_tasks["collect"].assert_called_once_with(str(task_id))
    queued_tasks["finalize"].assert_not_called()


@pytest.mark.parametrize(
    ("with_memories", "failure"),
    [
        (False, None),
        (True, None),
        (True, "item"),
        (True, "missing"),
        (True, "download"),
        (True, "upload"),
    ],
)
async def test_finalize_publishes_only_the_complete_state_after_translation(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    monkeypatch: pytest.MonkeyPatch,
    worker: MemoryObjectStore,
    failure: str | None,
    with_memories: bool,
) -> None:
    task_id, records = await make_job(async_test_db, sample_scenario, worker, with_memories=with_memories)
    chapter_ids = sorted({record.chapter_id for record in records})
    task = await async_test_db.get(TranslationTask, task_id)
    assert task is not None
    task.status = State.PROCESSED
    async_test_db.add(TranslationTaskAttempt(task_id=task_id, attempt_num=1, provider_output_id="provider-output"))
    await async_test_db.commit()

    def line(chapter_id: UUID, stream: str = "chapter") -> bytes:
        wire: dict[str, object] = {
            "custom_id": json.dumps({"chapter_id": str(chapter_id), "stream": stream}),
            "response": {
                "status_code": 200,
                "body": {
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "Texte traduit — français"},
                            "finish_reason": "stop",
                        },
                    ]
                },
            },
        }
        if failure == "item":
            wire["error"] = {"code": "failed", "message": "inference failed"}
        return json.dumps(wire, ensure_ascii=False).encode()

    lines = [line(chapter_id) for chapter_id in chapter_ids]
    if failure == "duplicate":
        lines.append(lines[0])
    elif failure == "missing":
        lines.pop()
    elif failure == "stream":
        lines[0] = line(chapter_ids[0], "memories")
    elif failure == "foreign":
        lines[0] = line(UUID(int=0))
    elif failure == "malformed":
        lines[0] = b"not json"
    output = b"\r\n".join(lines)

    class OutputClient(FakeBatchClient):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            assert output_id == "provider-output"
            # Split even multibyte characters, and omit the final newline.
            for offset in range(0, len(output), 3):
                yield output[offset : offset + 3]
            if failure == "download":
                raise ConnectionError("download interrupted")

    if failure == "upload":
        worker.upload_error = ConnectionError("upload interrupted")
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", OutputClient)
    if failure in ("download", "upload"):
        expected_error = "download interrupted" if failure == "download" else "upload interrupted"
        with pytest.raises(ConnectionError, match=expected_error):
            await collect(task_id)
    else:
        await collect(task_id)
        await finalize(task_id)
    async_test_db.expunge_all()
    task = await async_test_db.get(TranslationTask, task_id)
    assert task is not None
    assert task.claim_token is None and task.claim_expires_at is None
    if failure is not None:
        assert task.failed_at is not None and task.error is not None
        assert task.output_file_id is None
        attempts = list(
            await async_test_db.scalars(select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id))
        )
        if failure in ("download", "upload"):
            # Transient transport errors must not mark the attempt failed or leave extra stored files.
            assert task.status == State.COLLECTING
            assert len(attempts) == 1 and attempts[0].error_file_id is None and attempts[0].error is None
            assert len(worker.objects) == 1
            assert await async_test_db.scalar(select(func.count()).select_from(StoredFile)) == 1
        else:
            expected_error = {
                "duplicate": "Duplicate output",
                "missing": "Missing",
                "stream": "Unexpected output stream",
                "foreign": "Unexpected chapter",
                "item": "inference failed",
                "malformed": "Invalid JSON",
            }[failure]
            assert task.status == State.RECOVERING
            assert expected_error in task.error
            assert len(attempts) == 1 and attempts[0].error_file_id is not None
        return
    assert task.status == State.COMPLETE and task.failed_at is None
    assert task.output_file_id is not None
    stored = await async_test_db.get(StoredFile, task.output_file_id)
    assert stored is not None
    # The output is the full state: untouched streams copied forward, then the translated chapters.
    assert [record async for record in aiter_translation_records(fetch_stored_file(worker, stored))] == [
        *(record for record in records if isinstance(record, MemoriesRecord)),
        *(
            ChapterRecord(chapter_id=chapter_id, stream="chapter", payload="Texte traduit — français")
            for chapter_id in chapter_ids
        ),
    ]


async def test_prepare_and_finalize_translate_chapter_titles(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    worker: MemoryObjectStore,
    recording_codec: RecordingCodec,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task_id, records = await make_job(async_test_db, sample_scenario, worker)
    chapter_ids = [record.chapter_id for record in records if isinstance(record, ChapterRecord)]
    titled_records = [
        ChapterRecord(
            chapter_id=record.chapter_id,
            stream="chapter",
            payload=record.payload,
            title="雪夜初遇" if index == 0 else None,
        )
        for index, record in enumerate(records)
        if isinstance(record, ChapterRecord)
    ]
    loader_task = (
        await async_test_db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.stage_num == 0)
        )
    ).one()
    uploaded = await upload_file(
        worker,
        as_async_iter([b"".join(encode_translation_record(record) for record in titled_records)]),
        storage_name="test",
        bucket="test",
        namespace="translations",
        content_type="application/jsonl",
    )
    loader_task.output_file_id = await insert_file(async_test_db, uploaded)
    await async_test_db.commit()

    await prepare(task_id)
    assert len(recording_codec.items) == len(chapter_ids)
    by_chapter = {item.key.chapter_id: item.request for item in recording_codec.items}
    titled_req = by_chapter[chapter_ids[0]]
    assert "<title>...</title>" in titled_req.messages[0].content
    assert "Chapter title: 雪夜初遇" in titled_req.messages[1].content
    if len(chapter_ids) > 1:
        untitled_req = by_chapter[chapter_ids[1]]
        assert "<title>...</title>" not in untitled_req.messages[0].content
        assert "Chapter title:" not in untitled_req.messages[1].content

    # Finalize splits <title> into ChapterRecord.title and stores translated_title in staged outputs.
    async_test_db.expunge_all()
    task = await async_test_db.get(TranslationTask, task_id)
    attempt = await async_test_db.scalar(
        select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task_id)
    )
    assert task is not None and attempt is not None
    task.status = State.PROCESSED
    attempt.provider_output_id = "provider-output-titled"
    await async_test_db.commit()

    from pydantic import TypeAdapter

    from src.translations.codecs.openai_chat import OpenAIChatBatchCodec
    from src.translations.models import TranslationChapterOutput

    real_codec = OpenAIChatBatchCodec(TypeAdapter(TranslationDataKey), max_tokens_field="max_tokens")
    monkeypatch.setitem(MODEL_CODECS, "qwen-plus", lambda: real_codec)

    def result_line(chapter_id: UUID, content: str) -> bytes:
        custom_id = json.loads(
            real_codec.encode_request(BatchItem(key=TranslationDataKey(chapter_id, "chapter"), request=titled_req))
        )["custom_id"]
        return json.dumps(
            {
                "custom_id": custom_id,
                "response": {
                    "status_code": 200,
                    "body": {
                        "choices": [
                            {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
                        ]
                    },
                },
            },
            ensure_ascii=False,
        ).encode()

    output_lines = b"\n".join(
        [
            result_line(
                chapter_id,
                "  <TITLE>  First   Meeting on a Snowy Night  </TITLE>\r\n\r\nTranslated body."
                if index == 0
                else "Untitled body.",
            )
            for index, chapter_id in enumerate(chapter_ids)
        ]
    )

    class TitledOutputClient(FakeBatchClient):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            yield output_lines

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", TitledOutputClient)
    await collect(task_id)
    await finalize(task_id)

    async_test_db.expunge_all()
    staged_rows = {
        row.chapter_id: (row.translated_title, row.translated_text)
        for row in await async_test_db.scalars(select(TranslationChapterOutput))
    }
    assert staged_rows[chapter_ids[0]] == ("First Meeting on a Snowy Night", "Translated body.")
    if len(chapter_ids) > 1:
        assert staged_rows[chapter_ids[1]] == (None, "Untitled body.")
