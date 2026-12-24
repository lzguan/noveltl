import json
from collections.abc import AsyncIterator
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.files.access import insert_file, upload_file
from src.novels.models import Chapter, ChapterContent
from src.translations.actions.actions import ActionTaskContext, TaskSnapshot, TaskUpdate
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.staging import stage_chapter_outputs
from src.translations.clients.batch_jobs import BatchOutputId
from src.translations.clients.registry import BATCH_CLIENT_FACTORIES
from src.translations.jsonl import encode_translation_record
from src.translations.models import (
    TranslationChapterOutput,
    TranslationJobChapter,
    TranslationStage,
    TranslationTask,
    TranslationTaskAttempt,
)
from src.translations.records import ChapterRecord
from src.translations.schemas import TranslationJobCreate
from src.translations.task_names import TRANSLATE_FINALIZE, TRANSLATE_RECOVER
from src.translations.tasks.claims import TranslationClaimLostError
from src.translations.tasks.jobs import create_job
from src.translations.types import TranslationTaskStatus as State
from test_support.steps import run_step, step_task
from test_support.test_data.scenarios import DatabaseScenario
from tests.files.test_access import MemoryObjectStore
from tests.translations.test_translate import FakeBatchClient

finalize = run_step(TRANSLATE_FINALIZE)
recover = run_step(TRANSLATE_RECOVER)


async def _seed_translate_job(
    db: AsyncSession,
    scenario: DatabaseScenario,
    store: MemoryObjectStore,
    *,
    stage_count: int = 1,
    min_chapters: int = 1,
) -> tuple[UUID, list[TranslationTask], list[UUID]]:
    novel_id = scenario.novels["novel_1"].novel_id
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
    for num in range(1, min_chapters + 1):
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
                chapter_content_text=f"Source {num}",
                chapter_content_version=1,
            )
        )
    await db.commit()

    stages = [{"action": "translate", "config": {"model": "qwen-plus"}} for _ in range(stage_count)]
    job_id = await create_job(
        db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": novel_id,
                "config": {"batch_size": 10},
                "stages": stages,
            }
        ),
    )
    tasks = list(
        await db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id)
            .order_by(TranslationStage.stage_num)
        )
    )
    loader, *translate_tasks = tasks
    chapter_ids = sorted(
        await db.scalars(select(TranslationJobChapter.chapter_id).where(TranslationJobChapter.job_id == job_id))
    )
    uploaded = await upload_file(
        store,
        BytesIO(
            b"".join(
                encode_translation_record(ChapterRecord(chapter_id=chapter_id, stream="chapter", payload="Source"))
                for chapter_id in chapter_ids
            )
        ),
        storage_name="test",
        bucket="test",
        namespace="translations",
        content_type="application/jsonl",
    )
    loaded_file_id = await insert_file(db, uploaded)
    loader.status, loader.output_file_id = State.COMPLETE, loaded_file_id
    translate_tasks[0].status = State.PROCESSED
    db.add(
        TranslationTaskAttempt(
            task_id=translate_tasks[0].task_id, attempt_num=1, provider_output_id="provider-output"
        )
    )
    await db.commit()
    return job_id, translate_tasks, chapter_ids


def _output_client(chapter_ids: list[UUID], translated_text: str) -> type[FakeBatchClient]:
    payload = b"".join(
        json.dumps(
            {
                "custom_id": json.dumps({"chapter_id": str(chapter_id), "stream": "chapter"}),
                "response": {
                    "status_code": 200,
                    "body": {
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": f"{translated_text} {i}"},
                                "finish_reason": "stop",
                            }
                        ]
                    },
                },
            }
        ).encode()
        + b"\n"
        for i, chapter_id in enumerate(chapter_ids)
    )

    class OutputClient(FakeBatchClient):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            yield payload

    return OutputClient


async def test_stage_chapter_outputs_stages_final_stage_and_upserts_on_retry(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.translate.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.common.staging.get_async_object_store", lambda: store)

    job_id, (task,), chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, stage_count=1)
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", _output_client(chapter_ids, "First draft"))

    await finalize(task.task_id)

    async_test_db.expunge_all()
    rows = list(
        await async_test_db.scalars(
            select(TranslationChapterOutput)
            .where(TranslationChapterOutput.job_id == job_id)
            .order_by(TranslationChapterOutput.chapter_id)
        )
    )
    assert [(row.chapter_id, row.stage_id, row.translated_text) for row in rows] == [
        (chapter_id, task.stage_id, f"First draft {i}") for i, chapter_id in enumerate(chapter_ids)
    ]

    # Re-running finalization (retry) must overwrite staged outputs in place.
    refreshed = await async_test_db.get(TranslationTask, task.task_id)
    assert refreshed is not None
    refreshed.status = State.PROCESSED
    await async_test_db.commit()

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", _output_client(chapter_ids, "Revised draft"))
    await finalize(task.task_id)

    async_test_db.expunge_all()
    updated_rows = list(
        await async_test_db.scalars(
            select(TranslationChapterOutput)
            .where(TranslationChapterOutput.job_id == job_id)
            .order_by(TranslationChapterOutput.chapter_id)
        )
    )
    assert [(row.chapter_id, row.stage_id, row.translated_text) for row in updated_rows] == [
        (chapter_id, task.stage_id, f"Revised draft {i}") for i, chapter_id in enumerate(chapter_ids)
    ]
    assert [row.created_at for row in updated_rows] == [row.created_at for row in rows]
    assert all(updated.updated_at >= original.updated_at for updated, original in zip(updated_rows, rows, strict=True))


async def test_stage_chapter_outputs_rolls_back_task_and_outputs_when_claim_is_lost(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.translate.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.common.staging.get_async_object_store", lambda: store)

    job_id, (task,), chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, stage_count=1)
    base_client = _output_client(chapter_ids, "Stale worker")

    class StealingClient(base_client):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            async with testing_async_session_local.begin() as other_session:
                stolen = await other_session.get(TranslationTask, task.task_id)
                assert stolen is not None
                stolen.claim_token = uuid4()
            async for chunk in super().fetch_batch_output(output_id):
                yield chunk

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", StealingClient)

    with pytest.raises(TranslationClaimLostError):
        await finalize(task.task_id)

    async_test_db.expunge_all()
    refreshed = await async_test_db.get(TranslationTask, task.task_id)
    assert refreshed is not None
    assert refreshed.output_file_id is None
    assert refreshed.status == State.FINALIZING
    staged_count = await async_test_db.scalar(
        select(func.count()).select_from(TranslationChapterOutput).where(TranslationChapterOutput.job_id == job_id)
    )
    assert staged_count == 0


async def test_stage_chapter_outputs_keeps_separate_rows_per_stage(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.translate.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.common.staging.get_async_object_store", lambda: store)
    monkeypatch.setattr(step_task("src.translations.actions.translate.prepare"), "kiq", AsyncMock())

    job_id, (first_task, second_task), chapter_ids = await _seed_translate_job(
        async_test_db, sample_scenario, store, stage_count=2
    )
    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", _output_client(chapter_ids, "Stage 1"))

    await finalize(first_task.task_id)

    refreshed_second = await async_test_db.get(TranslationTask, second_task.task_id)
    assert refreshed_second is not None
    refreshed_second.status = State.PROCESSED
    async_test_db.add(
        TranslationTaskAttempt(
            task_id=second_task.task_id, attempt_num=1, provider_output_id="provider-output-stage-2"
        )
    )
    await async_test_db.commit()

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", _output_client(chapter_ids, "Stage 2"))
    await finalize(second_task.task_id)

    async_test_db.expunge_all()
    stage1_rows = list(
        await async_test_db.scalars(
            select(TranslationChapterOutput)
            .where(
                TranslationChapterOutput.job_id == job_id,
                TranslationChapterOutput.stage_id == first_task.stage_id,
            )
            .order_by(TranslationChapterOutput.chapter_id)
        )
    )
    stage2_rows = list(
        await async_test_db.scalars(
            select(TranslationChapterOutput)
            .where(
                TranslationChapterOutput.job_id == job_id,
                TranslationChapterOutput.stage_id == second_task.stage_id,
            )
            .order_by(TranslationChapterOutput.chapter_id)
        )
    )
    assert [(row.chapter_id, row.translated_text) for row in stage1_rows] == [
        (chapter_id, f"Stage 1 {i}") for i, chapter_id in enumerate(chapter_ids)
    ]
    assert [(row.chapter_id, row.translated_text) for row in stage2_rows] == [
        (chapter_id, f"Stage 2 {i}") for i, chapter_id in enumerate(chapter_ids)
    ]


async def test_stage_chapter_outputs_releases_db_transaction_during_storage_fetch(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed_in_txn: list[bool] = []

    class ObservingStore(MemoryObjectStore):
        async def fetch(self, key: str, *, chunk_size: int = 1024 * 1024) -> AsyncIterator[bytes]:
            observed_in_txn.append(async_test_db.in_transaction())
            async for chunk in super().fetch(key, chunk_size=chunk_size):
                yield chunk

    store = ObservingStore()
    monkeypatch.setattr("src.translations.actions.common.staging.get_async_object_store", lambda: store)
    job_id, (task,), chapter_ids = await _seed_translate_job(async_test_db, sample_scenario, store, stage_count=1)
    snapshot = TaskSnapshot(
        task_id=task.task_id,
        stage_id=task.stage_id,
        batch_id=task.batch_id,
        output_file_id=task.output_file_id,
    )
    context = ActionTaskContext(db=async_test_db, task=snapshot)

    @stage_chapter_outputs
    async def produce(ctx: ActionTaskContext) -> TaskUpdate:
        async def lines() -> AsyncIterator[bytes]:
            for chapter_id in chapter_ids:
                yield encode_translation_record(ChapterRecord(chapter_id=chapter_id, stream="chapter", payload="Clean"))

        output_file_id = await store_lines(ctx, store, lines())
        return TaskUpdate(output_file_id=output_file_id)

    result = await produce(context)
    assert result.output_file_id is not None

    assert observed_in_txn == [False]
    assert async_test_db.in_transaction()
    staged_count = await async_test_db.scalar(
        select(func.count()).select_from(TranslationChapterOutput).where(TranslationChapterOutput.job_id == job_id)
    )
    assert staged_count == len(chapter_ids)
    await async_test_db.rollback()


async def test_partial_failure_stages_salvaged_chapters_and_preserves_staged_at_on_retry(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.translate.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.common.staging.get_async_object_store", lambda: store)
    monkeypatch.setattr(step_task("src.translations.actions.translate.submit"), "kiq", AsyncMock())

    job_id, (task,), chapter_ids = await _seed_translate_job(
        async_test_db, sample_scenario, store, stage_count=1, min_chapters=2
    )
    assert len(chapter_ids) >= 2
    ok_id, failed_id = chapter_ids[0], chapter_ids[1]

    partial_payload = (
        json.dumps(
            {
                "custom_id": json.dumps({"chapter_id": str(ok_id), "stream": "chapter"}),
                "response": {
                    "status_code": 200,
                    "body": {
                        "choices": [
                            {
                                "index": 0,
                                "message": {
                                    "role": "assistant",
                                    "content": "<title>  Staged   Title </title>\n\nBody 1",
                                },
                                "finish_reason": "stop",
                            }
                        ]
                    },
                },
            }
        ).encode()
        + b"\n"
        + json.dumps(
            {
                "custom_id": json.dumps({"chapter_id": str(failed_id), "stream": "chapter"}),
                "error": {"code": "data_inspection_failed", "message": "Inappropriate content"},
            }
        ).encode()
        + b"\n"
    )

    class PartialClient(FakeBatchClient):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            yield partial_payload

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", PartialClient)

    with pytest.raises(ValueError, match="Inappropriate content"):
        await finalize(task.task_id)

    async_test_db.expunge_all()
    refreshed = await async_test_db.get(TranslationTask, task.task_id)
    assert refreshed is not None
    assert refreshed.status == State.FINALIZING
    assert refreshed.failed_at is not None
    assert refreshed.output_file_id is None

    staged = list(
        await async_test_db.scalars(select(TranslationChapterOutput).where(TranslationChapterOutput.job_id == job_id))
    )
    assert len(staged) == 1
    assert staged[0].chapter_id == ok_id
    assert staged[0].translated_title == "Staged Title"
    assert staged[0].translated_text == "Body 1"
    first_staged_at = staged[0].updated_at

    # Simulate retry succeeding for the remaining chapters only.
    remaining_ids = [cid for cid in chapter_ids if cid != ok_id]
    retry_payload = b"".join(
        json.dumps(
            {
                "custom_id": json.dumps({"chapter_id": str(cid), "stream": "chapter"}),
                "response": {
                    "status_code": 200,
                    "body": {
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": f"Body retry {idx}"},
                                "finish_reason": "stop",
                            }
                        ]
                    },
                },
            }
        ).encode()
        + b"\n"
        for idx, cid in enumerate(remaining_ids, start=2)
    )

    class RetryClient(FakeBatchClient):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            yield retry_payload

    refreshed.status = State.PROCESSED
    refreshed.failed_at = None
    refreshed.error = None
    async_test_db.add(
        TranslationTaskAttempt(task_id=task.task_id, attempt_num=2, provider_output_id="provider-output-2")
    )
    await async_test_db.commit()

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", RetryClient)
    await finalize(task.task_id)

    async_test_db.expunge_all()
    all_staged = {
        row.chapter_id: row
        for row in await async_test_db.scalars(
            select(TranslationChapterOutput).where(TranslationChapterOutput.job_id == job_id)
        )
    }
    assert set(all_staged) == set(chapter_ids)
    # Previously salvaged chapter was unchanged, so updated_at must stay intact while the new chapter has a later timestamp.
    assert all_staged[ok_id].updated_at == first_staged_at
    assert all_staged[failed_id].updated_at > first_staged_at
    assert all_staged[failed_id].translated_text == "Body retry 2"


async def test_partial_failure_does_not_stage_when_claim_is_lost(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.translate.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.common.staging.get_async_object_store", lambda: store)

    job_id, (task,), chapter_ids = await _seed_translate_job(
        async_test_db, sample_scenario, store, stage_count=1, min_chapters=2
    )
    ok_id = chapter_ids[0]
    partial_payload = (
        json.dumps(
            {
                "custom_id": json.dumps({"chapter_id": str(ok_id), "stream": "chapter"}),
                "response": {
                    "status_code": 200,
                    "body": {
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": "Stale salvaged"},
                                "finish_reason": "stop",
                            }
                        ]
                    },
                },
            }
        ).encode()
        + b"\n"
    )

    class StealingPartialClient(FakeBatchClient):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            async with testing_async_session_local.begin() as other_session:
                stolen = await other_session.get(TranslationTask, task.task_id)
                assert stolen is not None
                stolen.claim_token = uuid4()
            yield partial_payload

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", StealingPartialClient)

    with pytest.raises(ValueError, match="Missing"):
        await finalize(task.task_id)

    async_test_db.expunge_all()
    staged_count = await async_test_db.scalar(
        select(func.count()).select_from(TranslationChapterOutput).where(TranslationChapterOutput.job_id == job_id)
    )
    attempt = await async_test_db.scalar(
        select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
    )
    assert staged_count == 0
    assert attempt is not None and attempt.error_file_id is None and attempt.attempt_output_file_id is None


async def test_recover_unarchived_fallback_stages_salvaged_chapters(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.translate.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.common.staging.get_async_object_store", lambda: store)
    monkeypatch.setattr(step_task("src.translations.actions.translate.submit"), "kiq", AsyncMock())

    job_id, (task,), chapter_ids = await _seed_translate_job(
        async_test_db, sample_scenario, store, stage_count=1, min_chapters=2
    )
    assert len(chapter_ids) >= 2
    ok_id = chapter_ids[0]

    task.status = State.RECOVERING
    attempt = await async_test_db.scalar(
        select(TranslationTaskAttempt).where(TranslationTaskAttempt.task_id == task.task_id)
    )
    assert attempt is not None
    attempt.provider_batch_id = "provider-batch-unarchived"
    attempt.provider_output_id = "provider-output-unarchived"
    await async_test_db.commit()

    partial_payload = (
        json.dumps(
            {
                "custom_id": json.dumps({"chapter_id": str(ok_id), "stream": "chapter"}),
                "response": {
                    "status_code": 200,
                    "body": {
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": "Recovered body"},
                                "finish_reason": "stop",
                            }
                        ]
                    },
                },
            }
        ).encode()
        + b"\n"
    )

    class PartialClient(FakeBatchClient):
        async def fetch_batch_output(self, output_id: BatchOutputId) -> AsyncIterator[bytes]:
            yield partial_payload

    monkeypatch.setitem(BATCH_CLIENT_FACTORIES, "qwen-plus", PartialClient)

    await recover(task.task_id)

    async_test_db.expunge_all()
    staged = list(
        await async_test_db.scalars(select(TranslationChapterOutput).where(TranslationChapterOutput.job_id == job_id))
    )
    assert [(row.chapter_id, row.translated_text) for row in staged] == [(ok_id, "Recovered body")]
