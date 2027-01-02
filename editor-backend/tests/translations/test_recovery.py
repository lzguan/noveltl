import json
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.files.access import fetch_file, insert_file, upload_file
from src.files.async_storage import AsyncObjectWriter
from src.files.models import StoredFile
from src.memory.models import Memory, MemoryGroup
from src.memory.schemas import Memory as MemorySchema
from src.memory.types import Creator, MemoryType
from src.novels.models import Chapter, ChapterContent
from src.translations.clients.batch_jobs import (
    BatchJobClient,
    BatchJobComplete,
    BatchJobFailed,
    BatchJobId,
    BatchJobPoll,
    BatchOutputId,
    BatchOutputNotFoundError,
)
from src.translations.clients.registry import BATCH_CLIENT_FACTORIES
from src.translations.jsonl import aiter_translation_records, encode_translation_record
from src.translations.models import (
    TranslationChapterOutput,
    TranslationJobChapter,
    TranslationStage,
    TranslationTask,
    TranslationTaskAttempt,
)
from src.translations.records import ChapterRecord, MemoriesRecord, TranslationRecord
from src.translations.schemas import TranslationJobCreate
from src.translations.service import control_translation_job
from src.translations.task_names import (
    PRUNE_MEMORIES_COLLECT,
    PRUNE_MEMORIES_FINALIZE,
    PRUNE_MEMORIES_POLL,
    PRUNE_MEMORIES_PREPARE,
    PRUNE_MEMORIES_RECOVER,
    PRUNE_MEMORIES_SUBMIT,
    TRANSLATE_COLLECT,
    TRANSLATE_FINALIZE,
    TRANSLATE_POLL,
    TRANSLATE_PREPARE,
    TRANSLATE_RECOVER,
    TRANSLATE_SUBMIT,
)
from src.translations.tasks.claims import TranslationClaimLostError
from src.translations.tasks.jobs import create_job
from src.translations.types import TranslationTaskStatus as State
from test_support.steps import run_step, step_task
from test_support.test_data.scenarios import DatabaseScenario
from tests.files.test_access import MemoryObjectStore

translate_prepare, translate_submit, translate_poll, translate_collect, translate_finalize, translate_recover = (
    run_step(name)
    for name in (
        TRANSLATE_PREPARE,
        TRANSLATE_SUBMIT,
        TRANSLATE_POLL,
        TRANSLATE_COLLECT,
        TRANSLATE_FINALIZE,
        TRANSLATE_RECOVER,
    )
)
prune_prepare, prune_submit, prune_poll, prune_collect, prune_finalize, prune_recover = (
    run_step(name)
    for name in (
        PRUNE_MEMORIES_PREPARE,
        PRUNE_MEMORIES_SUBMIT,
        PRUNE_MEMORIES_POLL,
        PRUNE_MEMORIES_COLLECT,
        PRUNE_MEMORIES_FINALIZE,
        PRUNE_MEMORIES_RECOVER,
    )
)


def _ok_line(custom_id: str, text: str) -> bytes:
    return (
        json.dumps(
            {
                "custom_id": custom_id,
                "response": {
                    "status_code": 200,
                    "body": {
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": text},
                                "finish_reason": "stop",
                            }
                        ]
                    },
                },
            }
        ).encode()
        + b"\n"
    )


def _err_line(custom_id: str, message: str, code: str = "content_filter") -> bytes:
    return json.dumps({"custom_id": custom_id, "error": {"message": message, "code": code}}).encode() + b"\n"


class ScriptedBatchClient(BatchJobClient):
    """Deterministic test double for multi-attempt provider batch runs."""

    def __init__(self, attempts: list[dict[str, object]], *, start_attempt: int = 1) -> None:
        self._attempts = attempts
        self._next_attempt = start_attempt
        self.submitted_custom_ids: list[list[str]] = []
        self.fetch_output_calls: list[BatchOutputId] = []
        self.fetch_error_calls: list[BatchJobId] = []

    async def create_batch_job(self, content: AsyncIterable[bytes]) -> BatchJobId:
        lines = b"".join([chunk async for chunk in content]).splitlines()
        self.submitted_custom_ids.append([json.loads(line)["custom_id"] for line in lines])
        attempt_num = self._next_attempt
        self._next_attempt += 1
        return BatchJobId(f"batch-{attempt_num}")

    async def poll_batch_job(self, job_id: BatchJobId) -> BatchJobPoll:
        spec = self._attempts[int(job_id.split("-")[1]) - 1]
        poll_error = spec.get("poll_error")
        if isinstance(poll_error, Exception):
            raise poll_error
        if "failed" in spec:
            return BatchJobFailed(str(spec["failed"]))
        return BatchJobComplete(BatchOutputId(f"out-{job_id.split('-')[1]}"))

    async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
        self.fetch_output_calls.append(output_id)
        idx = int(output_id.split("-")[1]) - 1
        spec = self._attempts[idx]
        on_fetch = spec.get("on_fetch")
        if callable(on_fetch):
            await on_fetch()
        fetch_error = spec.get("fetch_error")
        if isinstance(fetch_error, Exception):
            raise fetch_error
        payload = spec.get("output", b"")
        assert isinstance(payload, bytes)
        yield payload

    async def fetch_batch_errors(self, job_id: BatchJobId) -> AsyncIterator[bytes]:
        self.fetch_error_calls.append(job_id)
        idx = int(job_id.split("-")[1]) - 1
        payload = self._attempts[idx].get("errors", b"")
        assert isinstance(payload, bytes)
        if payload:
            yield payload


def _key_for(custom_id: str) -> UUID:
    return UUID(json.loads(custom_id)["chapter_id"])


async def _ensure_chapters(db: AsyncSession, novel_id: UUID, total: int) -> None:
    existing = dict(
        (await db.execute(select(Chapter.chapter_num, Chapter.chapter_id).where(Chapter.novel_id == novel_id))).all()
    )
    with_content = set(
        await db.scalars(
            select(Chapter.chapter_num)
            .join(ChapterContent, ChapterContent.chapter_id == Chapter.chapter_id)
            .where(Chapter.novel_id == novel_id)
        )
    )
    added = False
    for num in range(1, total + 1):
        if num in with_content:
            continue
        chapter_id = existing.get(num)
        if chapter_id is None:
            chapter = Chapter(novel_id=novel_id, chapter_num=num, chapter_title=f"Chapter {num}")
            db.add(chapter)
            await db.flush()
            chapter_id = chapter.chapter_id
        db.add(
            ChapterContent(
                chapter_id=chapter_id,
                chapter_content_text=f"Chapter {num} body",
                chapter_content_version=1,
            )
        )
        added = True
    if added:
        await db.commit()


async def _seed_translate_job(
    db: AsyncSession,
    scenario: DatabaseScenario,
    store: MemoryObjectStore,
    *,
    chapter_count: int = 2,
) -> tuple[UUID, TranslationTask, list[UUID]]:
    novel = scenario.novels["novel_1"]
    await _ensure_chapters(db, novel.novel_id, chapter_count)

    job_id = await create_job(
        db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": novel.novel_id,
                "config": {"batch_size": 10},
                "stages": [{"action": "translate", "config": {"model": "qwen-plus"}}],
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
    chapter_ids = list(
        await db.scalars(
            select(TranslationJobChapter.chapter_id)
            .where(TranslationJobChapter.job_id == job_id)
            .order_by(TranslationJobChapter.chapter_num)
        )
    )
    loaded = [
        ChapterRecord(chapter_id=cid, stream="chapter", payload=f"Source {idx}", title=f"Src Title {idx}")
        for idx, cid in enumerate(chapter_ids, start=1)
    ]
    uploaded = await upload_file(
        store,
        BytesIO(b"".join(encode_translation_record(record) for record in loaded)),
        storage_name="test",
        bucket="test",
        namespace="translations",
        content_type="application/jsonl",
    )
    loader.status = State.COMPLETE
    loader.output_file_id = await insert_file(db, uploaded)
    task.status = State.READY
    await db.commit()
    return job_id, task, chapter_ids


@pytest.fixture
def patched_env(
    testing_async_session_local: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> tuple[MemoryObjectStore, dict[str, AsyncMock]]:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    for module in ("translate", "prune_memories"):
        monkeypatch.setattr(f"src.translations.actions.{module}.get_async_object_store", lambda: store)
    dispatched: dict[str, AsyncMock] = {}
    for name in (
        TRANSLATE_PREPARE,
        TRANSLATE_SUBMIT,
        TRANSLATE_POLL,
        TRANSLATE_COLLECT,
        TRANSLATE_FINALIZE,
        TRANSLATE_RECOVER,
        PRUNE_MEMORIES_PREPARE,
        PRUNE_MEMORIES_SUBMIT,
        PRUNE_MEMORIES_POLL,
        PRUNE_MEMORIES_COLLECT,
        PRUNE_MEMORIES_FINALIZE,
        PRUNE_MEMORIES_RECOVER,
    ):
        mock = AsyncMock()
        monkeypatch.setattr(step_task(name), "kiq", mock)
        dispatched[name] = mock
    return store, dispatched


async def test_translate_partial_failure_recovers_only_failed_chapter_and_merges_on_finalize(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, dispatched = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store)
    assert len(chapter_ids) == 2
    ch1, ch2 = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "chapter"})

    client = ScriptedBatchClient(
        [
            {
                "output": _ok_line(cid1, "<title>Translated One</title>\n\nBody one.")
                + _err_line(cid2, "content filtered"),
                "errors": b'{"custom_id":"provider-err-2","error":{"message":"content filtered"}}\n',
            },
            {
                "output": _ok_line(cid2, "<title>Translated Two</title>\n\nBody two."),
            },
        ]
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    # Attempt 1: prepare -> submit -> poll -> collect -> finalize soft-fails to RECOVERING and stages ch1.
    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    failed = await async_test_db.get(TranslationTask, task.task_id)
    assert failed is not None
    assert failed.status == State.RECOVERING and failed.failed_at is not None
    assert failed.error is not None and "content filtered" in failed.error

    # Failure archive is persisted immediately on finalize failure (before Retry is ever clicked).
    failures = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.task_id == task.task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    )
    assert len(failures) == 1
    assert failures[0].attempt_num == 1
    assert failures[0].request_file_id is not None
    first_request_file_id = failures[0].request_file_id
    assert failures[0].provider_batch_id == "batch-1"
    assert failures[0].provider_output_id == "out-1"
    assert failures[0].attempt_output_file_id is not None
    assert failures[0].error_file_id is not None

    partial_file = await async_test_db.get(StoredFile, failures[0].attempt_output_file_id)
    error_file = await async_test_db.get(StoredFile, failures[0].error_file_id)
    assert partial_file is not None and error_file is not None
    salvaged_records = [r async for r in aiter_translation_records(fetch_file(store, partial_file))]
    assert [r.chapter_id for r in salvaged_records] == [ch1]
    error_lines = [json.loads(line) for line in b"".join([c async for c in fetch_file(store, error_file)]).splitlines()]
    assert any(entry.get("chapter_id") == str(ch2) and entry.get("source") == "output" for entry in error_lines)
    assert any(entry.get("source") == "provider_error" for entry in error_lines)

    # Retry transitions to RECOVERING and queues translate.recover.
    retried = await control_translation_job(
        async_test_db, sample_scenario.users["admin"], job_id, "retry", batch_id=task.batch_id
    )
    assert retried.dispatched_task_ids == [task.task_id]
    dispatched[TRANSLATE_RECOVER].assert_called_once_with(str(task.task_id))

    # Recover reads the already-archived partials from our S3 without calling the provider again.
    output_calls_before = len(client.fetch_output_calls)
    error_calls_before = len(client.fetch_error_calls)
    await translate_recover(task.task_id)
    assert len(client.fetch_output_calls) == output_calls_before
    assert len(client.fetch_error_calls) == error_calls_before
    dispatched[TRANSLATE_SUBMIT].assert_called_with(str(task.task_id))

    async_test_db.expunge_all()
    recovered = await async_test_db.get(TranslationTask, task.task_id)
    attempts = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.task_id == task.task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    )
    assert recovered is not None
    assert recovered.status == State.PREPARED
    assert [a.attempt_num for a in attempts] == [1, 2]
    assert attempts[1].provider_batch_id is None and attempts[1].provider_output_id is None
    assert attempts[1].request_file_id is not None and attempts[1].request_file_id != first_request_file_id

    # Attempt 2: submit only ch2 -> poll -> finalize merges ch1 + ch2 and stages both.
    await translate_submit(task.task_id)
    assert len(client.submitted_custom_ids) == 2
    assert [_key_for(cid) for cid in client.submitted_custom_ids[0]] == [ch1, ch2]
    assert [_key_for(cid) for cid in client.submitted_custom_ids[1]] == [ch2]

    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE and done.output_file_id is not None
    out_file = await async_test_db.get(StoredFile, done.output_file_id)
    assert out_file is not None
    final_records = {
        r.chapter_id: r
        async for r in aiter_translation_records(fetch_file(store, out_file))
        if isinstance(r, ChapterRecord)
    }
    assert final_records[ch1].title == "Translated One" and final_records[ch1].payload == "Body one."
    assert final_records[ch2].title == "Translated Two" and final_records[ch2].payload == "Body two."

    staged = {
        row.chapter_id: (row.translated_title, row.translated_text)
        for row in await async_test_db.scalars(select(TranslationChapterOutput))
    }
    assert staged == {
        ch1: ("Translated One", "Body one."),
        ch2: ("Translated Two", "Body two."),
    }


async def test_multi_attempt_recovery_handles_batch_job_failed_between_attempts(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, chapter_count=3)
    assert len(chapter_ids) == 3
    ch1, ch2, ch3 = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "chapter"})
    cid3 = json.dumps({"chapter_id": str(ch3), "stream": "chapter"})

    client = ScriptedBatchClient(
        [
            {"output": _ok_line(cid1, "One")},  # ch2 & ch3 missing
            {"failed": "expired", "errors": b'{"error":"batch expired"}\n'},  # poll fails in PROCESSING
            {"output": _ok_line(cid2, "Two")},  # ch3 still missing (2nd partial file)
            {"output": _ok_line(cid3, "Three")},
        ]
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    # Attempt 1: ch1 succeeds, ch2 & ch3 missing -> collect + finalize soft-fails to RECOVERING.
    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    await translate_recover(task.task_id)

    # Attempt 2: submits only [ch2, ch3], poll saves provider_batch_error -> collect fetches errors -> finalize soft-fails.
    await translate_submit(task.task_id)
    assert [_key_for(cid) for cid in client.submitted_custom_ids[1]] == [ch2, ch3]
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    poll_failures = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.task_id == task.task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    )
    assert [f.attempt_num for f in poll_failures] == [1, 2]
    assert poll_failures[1].provider_batch_error == "expired"
    assert poll_failures[1].attempt_output_file_id is None and poll_failures[1].error_file_id is not None

    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    output_calls_before = len(client.fetch_output_calls)
    error_calls_before = len(client.fetch_error_calls)
    await translate_recover(task.task_id)
    assert len(client.fetch_output_calls) == output_calls_before
    assert len(client.fetch_error_calls) == error_calls_before

    # Attempt 3: still skips ch1, submits [ch2, ch3]; ch2 succeeds and ch3 is missing -> 2nd partial archive.
    await translate_submit(task.task_id)
    assert [_key_for(cid) for cid in client.submitted_custom_ids[2]] == [ch2, ch3]
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    await translate_recover(task.task_id)

    # Attempt 4: skips both ch1 (attempt 1) and ch2 (attempt 3), submits only [ch3], merges all 3.
    await translate_submit(task.task_id)
    assert [_key_for(cid) for cid in client.submitted_custom_ids[3]] == [ch3]
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    failures = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.task_id == task.task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    )
    assert [f.attempt_num for f in failures] == [1, 2, 3, 4]
    assert failures[0].attempt_output_file_id is not None
    assert failures[1].attempt_output_file_id is None and failures[1].error_file_id is not None
    assert failures[2].attempt_output_file_id is not None
    assert failures[3].error is None and failures[3].error_file_id is None

    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE and done.output_file_id is not None
    out_file = await async_test_db.get(StoredFile, done.output_file_id)
    assert out_file is not None
    final_records = {
        r.chapter_id: r.payload
        async for r in aiter_translation_records(fetch_file(store, out_file))
        if isinstance(r, ChapterRecord)
    }
    assert final_records == {ch1: "One", ch2: "Two", ch3: "Three"}


async def test_prune_memories_partial_failure_recovers_only_failed_chapter(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    novel = sample_scenario.novels["novel_1"]
    await _ensure_chapters(async_test_db, novel.novel_id, 2)
    group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Pruning", memory_language=novel.language_code)
    async_test_db.add(group)
    await async_test_db.flush()
    memory = Memory(
        memory_group_id=group.memory_group_id,
        memory_observed_in=sample_scenario.contents["chapter_1_v2"].chapter_content_id,
        memory_type=MemoryType.FACT,
        memory_content="Keep me",
        memory_start_num=0,
        creator_type=Creator.USER,
        plugin_name="continuity",
    )
    async_test_db.add(memory)
    await async_test_db.flush()
    candidate = MemorySchema.model_validate(memory)

    job_id = await create_job(
        async_test_db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": novel.novel_id,
                "config": {"batch_size": 10},
                "inputs": {"memories": {"type": "memories", "memory_group_id": str(group.memory_group_id)}},
                "stages": [{"action": "prune_memories", "config": {"model": "qwen-plus"}}],
            }
        ),
    )
    loader, task = (
        await async_test_db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id)
            .order_by(TranslationStage.stage_num)
        )
    ).all()
    chapter_ids = list(
        await async_test_db.scalars(
            select(TranslationJobChapter.chapter_id)
            .where(TranslationJobChapter.job_id == job_id)
            .order_by(TranslationJobChapter.chapter_num)
        )
    )
    ch1, ch2 = chapter_ids
    loaded: list[TranslationRecord] = [
        ChapterRecord(chapter_id=cid, stream="chapter", payload="Text") for cid in chapter_ids
    ] + [MemoriesRecord(chapter_id=cid, stream="memories", payload=[candidate]) for cid in chapter_ids]
    uploaded = await upload_file(
        store,
        BytesIO(b"".join(encode_translation_record(r) for r in loaded)),
        storage_name="test",
        bucket="test",
        namespace="translations",
        content_type="application/jsonl",
    )
    loader.status = State.COMPLETE
    loader.output_file_id = await insert_file(async_test_db, uploaded)
    task.status = State.READY
    await async_test_db.commit()

    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "memories"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "memories"})
    client = ScriptedBatchClient(
        [
            {"output": _ok_line(cid1, "[0]") + _ok_line(cid2, "[99]")},
            {"output": _ok_line(cid2, "[]")},
        ]
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    await prune_prepare(task.task_id)
    await prune_submit(task.task_id)
    await prune_poll(task.task_id)
    await prune_collect(task.task_id)
    await prune_finalize(task.task_id)

    async_test_db.expunge_all()
    failed = await async_test_db.get(TranslationTask, task.task_id)
    assert failed is not None and failed.status == State.RECOVERING and failed.failed_at is not None
    assert failed.error is not None and "Invalid memory index" in failed.error
    archived = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
        )
    )
    assert len(archived) == 1
    assert archived[0].attempt_output_file_id is not None and archived[0].error_file_id is not None

    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    output_calls_before = len(client.fetch_output_calls)
    error_calls_before = len(client.fetch_error_calls)
    await prune_recover(task.task_id)
    assert len(client.fetch_output_calls) == output_calls_before
    assert len(client.fetch_error_calls) == error_calls_before
    await prune_submit(task.task_id)
    assert [_key_for(cid) for cid in client.submitted_custom_ids[1]] == [ch2]

    await prune_poll(task.task_id)
    await prune_collect(task.task_id)
    await prune_finalize(task.task_id)

    async_test_db.expunge_all()
    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE and done.output_file_id is not None
    out_file = await async_test_db.get(StoredFile, done.output_file_id)
    assert out_file is not None
    records = [r async for r in aiter_translation_records(fetch_file(store, out_file))]
    pruned = {r.chapter_id: [m.memory_id for m in r.payload] for r in records if isinstance(r, MemoriesRecord)}
    chapters = {r.chapter_id: r.payload for r in records if isinstance(r, ChapterRecord)}
    assert pruned == {ch1: [candidate.memory_id], ch2: []}
    assert chapters == {ch1: "Text", ch2: "Text"}


async def test_collect_skips_attempt_update_when_claim_is_lost(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store)
    ch1, _ = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})

    async def revoke_claim() -> None:
        async with testing_async_session_local() as other_db:
            await control_translation_job(
                other_db, sample_scenario.users["admin"], job_id, "cancel", batch_id=task.batch_id
            )

    client = ScriptedBatchClient([{"output": _ok_line(cid1, "One"), "on_fetch": revoke_claim}])
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    task.status = State.PROCESSED
    async_test_db.add(
        TranslationTaskAttempt(
            task_id=task.task_id, attempt_num=1, provider_batch_id="batch-1", provider_output_id="out-1"
        )
    )
    await async_test_db.commit()

    with pytest.raises(TranslationClaimLostError):
        await translate_collect(task.task_id)

    async_test_db.expunge_all()
    attempts = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
        )
    )
    assert len(attempts) == 1
    assert attempts[0].attempt_output_file_id is None and attempts[0].error_file_id is None
    assert attempts[0].error is None


async def test_collect_handles_expired_provider_output_and_recover_rebuilds_all_chapters(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store)
    ch1, ch2 = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "chapter"})

    client = ScriptedBatchClient(
        [
            {"fetch_error": BatchOutputNotFoundError("file expired")},
            {"output": _ok_line(cid1, "Rebuilt One") + _ok_line(cid2, "Rebuilt Two")},
        ],
        start_attempt=2,
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    task.status = State.PROCESSED
    async_test_db.add(
        TranslationTaskAttempt(
            task_id=task.task_id, attempt_num=1, provider_batch_id="batch-1", provider_output_id="out-1"
        )
    )
    await async_test_db.commit()

    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    output_calls_before = len(client.fetch_output_calls)
    await translate_recover(task.task_id)
    assert len(client.fetch_output_calls) == output_calls_before

    async_test_db.expunge_all()
    recovered = await async_test_db.get(TranslationTask, task.task_id)
    assert recovered is not None and recovered.status == State.PREPARED

    attempts = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.task_id == task.task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    )
    assert [a.attempt_num for a in attempts] == [1, 2]
    assert attempts[0].attempt_output_file_id is None and attempts[0].error_file_id is not None
    assert attempts[1].provider_batch_id is None and attempts[1].provider_output_id is None

    await translate_submit(task.task_id)
    assert [_key_for(cid) for cid in client.submitted_custom_ids[0]] == [ch1, ch2]
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE


async def test_duplicate_output_with_no_missing_chapters_retries_without_colliding(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, chapter_count=1)
    (ch1,) = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})

    client = ScriptedBatchClient(
        [
            {"output": _ok_line(cid1, "First") + _ok_line(cid1, "Duplicate")},
            {"output": _ok_line(cid1, "Clean Retry")},
        ]
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    # Because remaining_ids was empty, collect must NOT save ch1 as attempt output (would block retry).
    async_test_db.expunge_all()
    failed = await async_test_db.get(TranslationTask, task.task_id)
    assert failed is not None and failed.status == State.RECOVERING
    assert failed.error is not None and "Duplicate output stream" in failed.error
    failures = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
        )
    )
    assert len(failures) == 1
    assert failures[0].attempt_output_file_id is None and failures[0].error_file_id is not None

    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    await translate_recover(task.task_id)
    await translate_submit(task.task_id)
    assert [_key_for(cid) for cid in client.submitted_custom_ids[1]] == [ch1]
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE and done.output_file_id is not None
    out_file = await async_test_db.get(StoredFile, done.output_file_id)
    assert out_file is not None
    final_records = [
        r async for r in aiter_translation_records(fetch_file(store, out_file)) if isinstance(r, ChapterRecord)
    ]
    assert [(r.chapter_id, r.payload) for r in final_records] == [(ch1, "Clean Retry")]


async def test_transient_transport_errors_retry_in_place_without_rebilling(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, dispatched = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store)
    ch1, ch2 = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "chapter"})

    attempt1: dict[str, object] = {
        "poll_error": ConnectionError("temporary poll timeout"),
        "fetch_error": ConnectionError("temporary network drop"),
    }
    client = ScriptedBatchClient([attempt1])
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    # Attempt 1: transient poll failure must stay PROCESSING and retry poll without re-submitting.
    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    with pytest.raises(ConnectionError, match="temporary poll timeout"):
        await translate_poll(task.task_id)

    async_test_db.expunge_all()
    stuck_poll = await async_test_db.get(TranslationTask, task.task_id)
    assert stuck_poll is not None and stuck_poll.status == State.PROCESSING and stuck_poll.failed_at is not None

    attempt1.pop("poll_error")
    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    dispatched[TRANSLATE_POLL].assert_called_with(str(task.task_id))
    await translate_poll(task.task_id)

    # Transient download failure during collect must stay COLLECTING and retry collect without re-submitting.
    with pytest.raises(ConnectionError, match="temporary network drop"):
        await translate_collect(task.task_id)

    async_test_db.expunge_all()
    stuck = await async_test_db.get(TranslationTask, task.task_id)
    attempts = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
        )
    )
    assert stuck is not None and stuck.status == State.COLLECTING and stuck.failed_at is not None
    assert len(attempts) == 1 and attempts[0].error_file_id is None and attempts[0].error is None

    # Retry resets COLLECTING -> PROCESSED and dispatches collect (zero provider re-submissions).
    attempt1.pop("fetch_error")
    attempt1["output"] = _ok_line(cid1, "Original One") + _ok_line(cid2, "Original Two")
    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    dispatched[TRANSLATE_COLLECT].assert_called_with(str(task.task_id))
    await translate_collect(task.task_id)

    # Transient S3 upload error during finalize must stay FINALIZING and retry finalize locally (0 provider fetches).
    store.upload_error = ConnectionError("temporary S3 outage")
    with pytest.raises(ConnectionError, match="temporary S3 outage"):
        await translate_finalize(task.task_id)
    store.upload_error = None

    fetch_calls_before = len(client.fetch_output_calls)
    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    dispatched[TRANSLATE_FINALIZE].assert_called_with(str(task.task_id))
    await translate_finalize(task.task_id)

    assert len(client.submitted_custom_ids) == 1
    assert len(client.fetch_output_calls) == fetch_calls_before
    async_test_db.expunge_all()
    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE


def _qwen_response_err_line(custom_id: str, message: str, code: str) -> bytes:
    return (
        json.dumps(
            {
                "custom_id": custom_id,
                "response": {
                    "status_code": 400,
                    "body": {"error": {"message": message, "code": code}},
                },
                "error": None,
            }
        ).encode()
        + b"\n"
    )


async def test_collect_decodes_provider_error_file_and_avoids_redundant_missing(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    _, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, chapter_count=3)
    ch1, ch2, ch3 = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "chapter"})

    client = ScriptedBatchClient(
        [
            {
                "output": _ok_line(cid1, "Body one."),
                "errors": _qwen_response_err_line(
                    cid2, "Input data may contain inappropriate content.", "data_inspection_failed"
                )
                + b'{"unparseable":"raw-line"}\n',
            }
        ]
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    failed = await async_test_db.get(TranslationTask, task.task_id)
    assert failed is not None and failed.status == State.RECOVERING and failed.error is not None
    assert "data_inspection_failed" in failed.error
    assert "Input data may contain inappropriate content." in failed.error

    failures = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
        )
    )
    assert len(failures) == 1 and failures[0].error_file_id is not None
    error_file = await async_test_db.get(StoredFile, failures[0].error_file_id)
    assert error_file is not None
    error_lines = [json.loads(line) for line in b"".join([c async for c in fetch_file(store, error_file)]).splitlines()]

    # ch2 was decoded from the provider error file and must not also be recorded as "missing".
    assert any(
        e.get("source") == "provider_error"
        and e.get("chapter_id") == str(ch2)
        and e.get("code") == "data_inspection_failed"
        and e.get("error") == "Input data may contain inappropriate content."
        for e in error_lines
    )
    assert any(e.get("source") == "provider_error" and "raw" in e for e in error_lines)
    missing_ids = [e.get("chapter_id") for e in error_lines if e.get("source") == "missing"]
    assert missing_ids == [str(ch3)]


async def test_poll_failed_batch_surfaces_decoded_provider_error_file_reason(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    _, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, chapter_count=1)
    ch1 = chapter_ids[0]
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})

    client = ScriptedBatchClient(
        [
            {
                "failed": "Batch job batch-1 completed without an output file ID (error_file_id=err-1)",
                "errors": _qwen_response_err_line(
                    cid1, "Input data may contain inappropriate content.", "data_inspection_failed"
                ),
            }
        ]
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    failed = await async_test_db.get(TranslationTask, task.task_id)
    assert failed is not None and failed.status == State.RECOVERING and failed.error is not None
    assert "data_inspection_failed" in failed.error
    assert "completed without an output file ID" in failed.error

    failures = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
        )
    )
    assert len(failures) == 1 and failures[0].error_file_id is not None
    error_file = await async_test_db.get(StoredFile, failures[0].error_file_id)
    assert error_file is not None
    error_lines = [json.loads(line) for line in b"".join([c async for c in fetch_file(store, error_file)]).splitlines()]
    assert any(
        e.get("source") == "provider_error"
        and e.get("chapter_id") == str(ch1)
        and e.get("code") == "data_inspection_failed"
        for e in error_lines
    )


async def test_recover_rolls_back_new_attempt_when_claim_is_lost(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store)
    ch1, _ = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})

    client = ScriptedBatchClient([{"output": _ok_line(cid1, "One")}])
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)
    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")

    original_create = store.create

    @asynccontextmanager
    async def cancelling_create(
        key: str,
        *,
        content_type: str,
        content_encoding: str | None = None,
    ) -> AsyncGenerator[AsyncObjectWriter]:
        async with testing_async_session_local() as other_db:
            await control_translation_job(
                other_db, sample_scenario.users["admin"], job_id, "cancel", batch_id=task.batch_id
            )
        async with original_create(key, content_type=content_type, content_encoding=content_encoding) as writer:
            yield writer

    monkeypatch.setattr(store, "create", cancelling_create)

    with pytest.raises(TranslationClaimLostError):
        await translate_recover(task.task_id)

    async_test_db.expunge_all()
    attempts = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.task_id == task.task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    )
    assert [a.attempt_num for a in attempts] == [1]


async def test_finalize_invokes_batch_cleanup_and_ignores_cleanup_errors(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, chapter_count=2)
    ch1, ch2 = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "chapter"})

    cleaned: list[BatchJobId] = []

    class CleanupClient(ScriptedBatchClient):
        async def cleanup_batch_job(self, job_id: BatchJobId) -> None:
            cleaned.append(job_id)
            if len(cleaned) == 1:
                raise RuntimeError("transient S3 delete error")

    client = CleanupClient([{"output": _ok_line(cid1, "One")}, {"output": _ok_line(cid2, "Two")}])
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    # Attempt 1 soft-fails (ch2 missing); cleanup error must not abort finalization.
    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    failed = await async_test_db.get(TranslationTask, task.task_id)
    assert failed is not None and failed.status == State.RECOVERING
    assert cleaned == [BatchJobId("batch-1")]

    # Attempt 2 succeeds; cleanup runs for batch-2.
    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    await translate_recover(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE
    assert cleaned == [BatchJobId("batch-1"), BatchJobId("batch-2")]


async def test_duplicate_output_for_one_chapter_salvages_other_clean_chapters(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    patched_env: tuple[MemoryObjectStore, dict[str, AsyncMock]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = patched_env
    job_id, task, chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, chapter_count=2)
    ch1, ch2 = chapter_ids
    cid1 = json.dumps({"chapter_id": str(ch1), "stream": "chapter"})
    cid2 = json.dumps({"chapter_id": str(ch2), "stream": "chapter"})

    client = ScriptedBatchClient(
        [
            {"output": _ok_line(cid1, "Clean One") + _ok_line(cid2, "Dup A") + _ok_line(cid2, "Dup B")},
            {"output": _ok_line(cid2, "Clean Two")},
        ]
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", lambda: client)

    await translate_prepare(task.task_id)
    await translate_submit(task.task_id)
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    failed = await async_test_db.get(TranslationTask, task.task_id)
    assert failed is not None and failed.status == State.RECOVERING
    assert failed.error is not None and "Duplicate output stream" in failed.error
    attempts = list(
        await async_test_db.scalars(
            select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
        )
    )
    assert len(attempts) == 1
    assert attempts[0].attempt_output_file_id is not None
    salvaged_file = await async_test_db.get(StoredFile, attempts[0].attempt_output_file_id)
    assert salvaged_file is not None
    salvaged = [r async for r in aiter_translation_records(fetch_file(store, salvaged_file))]
    assert [(r.chapter_id, r.payload) for r in salvaged if isinstance(r, ChapterRecord)] == [(ch1, "Clean One")]

    await control_translation_job(async_test_db, sample_scenario.users["admin"], job_id, "retry")
    await translate_recover(task.task_id)
    await translate_submit(task.task_id)
    assert [_key_for(cid) for cid in client.submitted_custom_ids[1]] == [ch2]
    await translate_poll(task.task_id)
    await translate_collect(task.task_id)
    await translate_finalize(task.task_id)

    async_test_db.expunge_all()
    done = await async_test_db.get(TranslationTask, task.task_id)
    assert done is not None and done.status == State.COMPLETE and done.output_file_id is not None
    out_file = await async_test_db.get(StoredFile, done.output_file_id)
    assert out_file is not None
    final_records = {
        r.chapter_id: r.payload
        async for r in aiter_translation_records(fetch_file(store, out_file))
        if isinstance(r, ChapterRecord)
    }
    assert final_records == {ch1: "Clean One", ch2: "Clean Two"}
