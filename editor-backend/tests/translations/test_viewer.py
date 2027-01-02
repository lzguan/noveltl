import json
from datetime import timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from src.auth.utils import create_user_access_token
from src.files.access import insert_file, upload_file
from src.lib.aiter import as_async_iter
from src.novels.models import Chapter, ChapterContent
from src.translations.jsonl import encode_translation_record
from src.translations.models import (
    TranslationBatch,
    TranslationJob,
    TranslationJobChapter,
    TranslationStage,
    TranslationTask,
    TranslationTaskAttempt,
)
from src.translations.records import ChapterRecord
from src.translations.service import TranslationNotFoundError
from src.translations.types import TranslationTaskStatus as State
from src.translations.viewer import list_translation_jobs, read_translation_batches, read_translation_task_failures
from test_support.steps import step_task
from test_support.test_data.scenarios import DatabaseScenario
from tests.files.test_access import MemoryObjectStore


def seed_job(db: Session, novel_id: UUID) -> tuple[TranslationJob, list[list[TranslationTask]]]:
    job = TranslationJob(novel_id=novel_id, config={"batch_size": 1})
    db.add(job)
    db.flush()
    stages = [
        TranslationStage(job_id=job.job_id, stage_num=n, action="translate", config={"model": "qwen-plus"})
        for n in range(2)
    ]
    batches = [TranslationBatch(job_id=job.job_id, batch_num=n) for n in range(6)]
    db.add_all([*stages, *batches])
    db.flush()
    tasks = [
        [
            TranslationTask(
                stage_id=stage.stage_id,
                batch_id=batch.batch_id,
                status=State.READY if stage.stage_num == 0 else State.WAITING,
            )
            for stage in stages
        ]
        for batch in batches
    ]
    db.add_all([task for batch in tasks for task in batch])
    db.commit()
    return job, tasks


# The viewer needs authorized, bounded snapshots with SQL counts matching task
# states, including mixed failures and live/expired leases. Keep PostgreSQL real.
async def test_viewer_counts_pagination_and_access(
    test_db: Session, async_test_db: AsyncSession, sample_scenario: DatabaseScenario
) -> None:
    user = sample_scenario.users["admin"]
    novel_id = sample_scenario.novels["novel_1"].novel_id
    job, tasks = seed_job(test_db, novel_id)
    now = test_db.execute(select(func.now())).scalar_one()
    for task in tasks[0]:
        task.status = State.COMPLETE
    tasks[1][0].status = State.PROCESSING
    tasks[1][0].claim_token = uuid4()
    tasks[1][0].claim_expires_at = now + timedelta(minutes=5)
    tasks[2][0].failed_at, tasks[2][0].error = now, "Provider failure"
    for task in tasks[3]:
        task.failed_at, task.error = now, "Cancelled by user"
    tasks[5][0].status = State.PREPARING
    tasks[5][0].claim_token = uuid4()
    tasks[5][0].claim_expires_at = now - timedelta(minutes=1)
    test_db.commit()
    other, _ = seed_job(test_db, novel_id)
    foreign, _ = seed_job(test_db, sample_scenario.novels["novel_2"].novel_id)
    job.created_at = now - timedelta(hours=2)
    other.created_at = now - timedelta(hours=1)
    test_db.commit()
    page = await list_translation_jobs(async_test_db, user, novel_id, offset=0, limit=1)
    second = await list_translation_jobs(async_test_db, user, novel_id, offset=1, limit=1)
    assert page.total == second.total == 2
    assert [page.items[0].job_id, second.items[0].job_id] == [other.job_id, job.job_id]
    assert foreign.job_id not in {page.items[0].job_id, second.items[0].job_id}
    detail = await read_translation_batches(async_test_db, user, job.job_id, offset=0, limit=5)
    assert detail.total == 6 and len(detail.items) == 5
    assert [batch.batch_num for batch in detail.items] == list(range(5))
    assert all(len(batch.tasks) == 2 for batch in detail.items)
    assert detail.job.progress.model_dump() == dict(
        total_tasks=12,
        completed_tasks=2,
        total_batches=6,
        completed_batches=1,
        active_batches=1,
        failed_batches=1,
        cancelled_batches=1,
        startable_batches=1,
        resumable_batches=2,
        retryable_batches=2,
    )
    last = await read_translation_batches(async_test_db, user, job.job_id, offset=5, limit=5)
    assert [batch.batch_num for batch in last.items] == [5]
    assert last.job.progress == detail.job.progress
    assert (await list_translation_jobs(async_test_db, user, novel_id, offset=20, limit=5)).items == []
    for read in (
        lambda: list_translation_jobs(async_test_db, sample_scenario.users["user"], novel_id, offset=0, limit=5),
        lambda: read_translation_batches(async_test_db, sample_scenario.users["user"], job.job_id, offset=0, limit=5),
    ):
        with pytest.raises(TranslationNotFoundError):
            await read()


def test_viewer_routes_and_batch_control_scope(
    client: TestClient, test_db: Session, sample_scenario: DatabaseScenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = sample_scenario.users["admin"]
    novel_id = sample_scenario.novels["novel_1"].novel_id
    job, tasks = seed_job(test_db, novel_id)
    foreign, foreign_tasks = seed_job(test_db, novel_id)
    headers = {"Authorization": "Bearer " + create_user_access_token(user, timedelta(minutes=5))}
    url = f"/translation-jobs/{job.job_id}/batches"
    assert client.get(url).status_code == 401
    assert (
        client.get("/translation-jobs", params={"novelId": str(novel_id), "limit": 51}, headers=headers).status_code
        == 422
    )
    response = client.get("/translation-jobs", params={"novelId": str(novel_id), "limit": 1}, headers=headers)
    assert response.status_code == 200 and response.json()["total"] == 2
    response = client.get(url, params={"offset": 5}, headers=headers)
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    assert "claimToken" not in response.json()["items"][0]["tasks"][0]
    dispatched = []
    monkeypatch.setattr(
        step_task("src.translations.actions.translate.prepare"),
        "kiq",
        AsyncMock(side_effect=lambda task_id: dispatched.append(UUID(task_id))),
    )
    for operation in ("start", "resume"):
        result = client.post(f"{url}/{tasks[2][0].batch_id}/{operation}", headers=headers)
        assert result.status_code == 200
        assert result.json()["dispatchedTaskIds"] == [str(tasks[2][0].task_id)]
        assert result.json()["affectedBatchIds"] == [str(tasks[2][0].batch_id)]
        assert client.post(f"{url}/{foreign_tasks[0][0].batch_id}/{operation}", headers=headers).status_code == 404
    assert dispatched == [tasks[2][0].task_id] * 2


async def test_read_translation_task_failures_maps_chapters_and_enforces_scope(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryObjectStore()
    monkeypatch.setattr("src.translations.viewer.get_async_object_store", lambda: store)

    admin = sample_scenario.users["admin"]
    outsider = sample_scenario.users["user"]
    novel_id = sample_scenario.novels["novel_1"].novel_id

    chapters = list(
        await async_test_db.scalars(select(Chapter).where(Chapter.novel_id == novel_id).order_by(Chapter.chapter_num))
    )
    if len(chapters) < 2:
        for num in range(len(chapters) + 1, 3):
            ch = Chapter(novel_id=novel_id, chapter_num=num, chapter_title=f"Ch {num}")
            async_test_db.add(ch)
            await async_test_db.flush()
            async_test_db.add(
                ChapterContent(chapter_id=ch.chapter_id, chapter_content_text=f"Body {num}", chapter_content_version=1)
            )
            chapters.append(ch)
        await async_test_db.flush()
    ch1, ch2 = chapters[0], chapters[1]
    cc_ids: list[UUID] = []
    for ch in (ch1, ch2):
        cc_id = await async_test_db.scalar(
            select(ChapterContent.chapter_content_id).where(ChapterContent.chapter_id == ch.chapter_id).limit(1)
        )
        if cc_id is None:
            content = ChapterContent(
                chapter_id=ch.chapter_id, chapter_content_text=f"Body {ch.chapter_num}", chapter_content_version=1
            )
            async_test_db.add(content)
            await async_test_db.flush()
            cc_id = content.chapter_content_id
        cc_ids.append(cc_id)
    cc1, cc2 = cc_ids

    job = TranslationJob(novel_id=novel_id, config={"batch_size": 2})
    other_job = TranslationJob(novel_id=novel_id, config={"batch_size": 2})
    async_test_db.add_all([job, other_job])
    await async_test_db.flush()

    stage = TranslationStage(job_id=job.job_id, stage_num=1, action="translate", config={"model": "qwen-plus"})
    batch = TranslationBatch(job_id=job.job_id, batch_num=0)
    other_stage = TranslationStage(
        job_id=other_job.job_id, stage_num=1, action="translate", config={"model": "qwen-plus"}
    )
    other_batch = TranslationBatch(job_id=other_job.job_id, batch_num=0)
    async_test_db.add_all([stage, batch, other_stage, other_batch])
    await async_test_db.flush()

    async_test_db.add_all(
        [
            TranslationJobChapter(
                job_id=job.job_id,
                chapter_id=ch1.chapter_id,
                source_chapter_content_id=cc1,
                batch_id=batch.batch_id,
                chapter_num=ch1.chapter_num,
            ),
            TranslationJobChapter(
                job_id=job.job_id,
                chapter_id=ch2.chapter_id,
                source_chapter_content_id=cc2,
                batch_id=batch.batch_id,
                chapter_num=ch2.chapter_num,
            ),
        ]
    )
    task = TranslationTask(stage_id=stage.stage_id, batch_id=batch.batch_id, status=State.FINALIZING)
    other_task = TranslationTask(stage_id=other_stage.stage_id, batch_id=other_batch.batch_id, status=State.READY)
    async_test_db.add_all([task, other_task])
    await async_test_db.flush()

    # Empty failures list when no attempts are archived.
    empty = await read_translation_task_failures(async_test_db, admin, job.job_id, task.task_id)
    assert empty.task_id == task.task_id and empty.failures == []

    partial_upload = await upload_file(
        store,
        as_async_iter(
            [encode_translation_record(ChapterRecord(chapter_id=ch1.chapter_id, stream="chapter", payload="ok"))]
        ),
        storage_name="test",
        bucket="test",
        namespace="translations",
        content_type="application/jsonl",
    )
    error_lines = [
        json.dumps(
            {
                "source": "provider_error",
                "chapter_id": str(ch2.chapter_id),
                "stream": "chapter",
                "code": "data_inspection_failed",
                "error": "Input data may contain inappropriate content.",
            }
        ).encode(),
        json.dumps({"source": "provider_error", "raw": '{"legacy":"raw"}'}).encode(),
    ]
    error_upload = await upload_file(
        store,
        as_async_iter([b"\n".join(error_lines) + b"\n"]),
        storage_name="test",
        bucket="test",
        namespace="translations",
        content_type="application/jsonl",
    )
    partial_file_id = await insert_file(async_test_db, partial_upload)
    error_file_id = await insert_file(async_test_db, error_upload)
    async_test_db.add_all(
        [
            TranslationTaskAttempt(
                task_id=task.task_id,
                attempt_num=1,
                attempt_output_file_id=partial_file_id,
                error_file_id=error_file_id,
                provider_batch_id="batch-1",
                error="Archived attempt 1: salvaged 1 chapter(s), 1 remaining",
            ),
            TranslationTaskAttempt(
                task_id=task.task_id,
                attempt_num=2,
                attempt_output_file_id=partial_file_id,
                error_file_id=None,
                provider_batch_id="batch-2",
                error=None,
            ),
        ]
    )
    await async_test_db.commit()

    result = await read_translation_task_failures(async_test_db, admin, job.job_id, task.task_id)
    assert len(result.failures) == 1
    attempt = result.failures[0]
    assert attempt.attempt_num == 1
    assert attempt.provider_batch_id == "batch-1"
    assert attempt.salvaged_chapter_nums == [ch1.chapter_num]
    assert len(attempt.errors) == 2
    assert attempt.errors[0].source == "provider_error"
    assert attempt.errors[0].chapter_id == ch2.chapter_id
    assert attempt.errors[0].chapter_num == ch2.chapter_num
    assert attempt.errors[0].code == "data_inspection_failed"
    assert attempt.errors[0].error == "Input data may contain inappropriate content."
    assert attempt.errors[1].source == "provider_error"
    assert attempt.errors[1].raw == '{"legacy":"raw"}'
    assert attempt.errors[1].chapter_num is None

    for denied in (
        lambda: read_translation_task_failures(async_test_db, outsider, job.job_id, task.task_id),
        lambda: read_translation_task_failures(async_test_db, admin, job.job_id, other_task.task_id),
    ):
        with pytest.raises(TranslationNotFoundError):
            await denied()


def test_task_failures_route_auth_and_serialization(
    client: TestClient, test_db: Session, sample_scenario: DatabaseScenario
) -> None:
    admin = sample_scenario.users["admin"]
    novel_id = sample_scenario.novels["novel_1"].novel_id
    job, tasks = seed_job(test_db, novel_id)
    _, other_tasks = seed_job(test_db, novel_id)
    headers = {"Authorization": "Bearer " + create_user_access_token(admin, timedelta(minutes=5))}

    url = f"/translation-jobs/{job.job_id}/tasks/{tasks[0][0].task_id}/failures"
    assert client.get(url).status_code == 401
    response = client.get(url, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"taskId": str(tasks[0][0].task_id), "failures": []}
    assert (
        client.get(
            f"/translation-jobs/{job.job_id}/tasks/{other_tasks[0][0].task_id}/failures",
            headers=headers,
        ).status_code
        == 404
    )
