import logging
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.languages.models import Language
from src.memory.agent.config import JobParamsV1 as JobParams
from src.memory.agent.sweeper import MemoryJobSweepResult, sweep_memory_jobs
from src.memory.agent.tasks.jobs import make_job
from src.memory.exceptions import MemoryAgentEnqueueFailedException
from src.memory.models import MemoryChapterTask, MemoryGroup, MemoryJob
from src.memory.types import JobStatus
from src.novels.constants import NovelType
from src.novels.models import Chapter, Novel, SourceWork
from test_support.memory import RecordingMemoryAgentDispatcher

PARAMS = JobParams(model_name="deepseek:deepseek-v4-flash-low", toolsets={})


async def _setup_group_and_chapters(db: AsyncSession, chapter_count: int = 2) -> tuple[uuid.UUID, list[uuid.UUID]]:
    language = Language(language_name="Chinese", language_code="zh")
    source_work = SourceWork(source_work_title="Sweeper source")
    db.add_all([language, source_work])
    await db.flush()

    novel = Novel(
        novel_title="Sweeper novel",
        novel_description=None,
        novel_author=None,
        novel_type=NovelType.ORIGINAL,
        source_work_id=source_work.source_work_id,
        language_code=language.language_code,
    )
    db.add(novel)
    await db.flush()

    chapters = [
        Chapter(chapter_num=num, chapter_title=f"Chapter {num}", novel_id=novel.novel_id)
        for num in range(1, chapter_count + 1)
    ]
    group = MemoryGroup(
        memory_group_name="Sweeper group",
        novel_id=novel.novel_id,
        memory_language=language.language_code,
    )
    db.add_all([*chapters, group])
    await db.commit()
    return group.memory_group_id, [chapter.chapter_id for chapter in chapters]


async def _create_job_with_state(
    db: AsyncSession,
    memory_group_id: uuid.UUID,
    chapter_statuses: dict[uuid.UUID, JobStatus],
    *,
    claim_expires_offset: timedelta | None = None,
) -> uuid.UUID:
    job_id = await make_job(db, memory_group_id, None, None, PARAMS)
    for chapter_id, task_status in chapter_statuses.items():
        if task_status != JobStatus.PENDING:
            await db.execute(
                update(MemoryChapterTask)
                .where(
                    MemoryChapterTask.memory_job_id == job_id,
                    MemoryChapterTask.chapter_id == chapter_id,
                )
                .values(task_status=task_status)
            )
    if claim_expires_offset is not None:
        await db.execute(
            update(MemoryJob)
            .where(MemoryJob.memory_job_id == job_id)
            .values(
                claim_token=uuid.uuid4(),
                claim_expires_at=func.clock_timestamp() + claim_expires_offset,
            )
        )
    await db.commit()
    return job_id


async def test_sweep_re_enqueues_abandoned_jobs_and_skips_active_or_unstarted(
    async_test_db: AsyncSession,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    group_id, [ch1, ch2] = await _setup_group_and_chapters(async_test_db)

    expired_pending_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.COMPLETED, ch2: JobStatus.PENDING},
        claim_expires_offset=-timedelta(seconds=30),
    )
    expired_processing_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.PROCESSING, ch2: JobStatus.PENDING},
        claim_expires_offset=-timedelta(seconds=10),
    )
    orphaned_processing_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.PROCESSING, ch2: JobStatus.COMPLETED},
    )

    # Active, unstarted, failed-only, and completed jobs must not be re-enqueued.
    await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.PROCESSING, ch2: JobStatus.PENDING},
        claim_expires_offset=timedelta(minutes=3),
    )
    await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.PENDING, ch2: JobStatus.PENDING},
    )
    await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.FAILED, ch2: JobStatus.COMPLETED},
    )
    await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.COMPLETED, ch2: JobStatus.COMPLETED},
    )

    dispatcher = RecordingMemoryAgentDispatcher()
    result = await sweep_memory_jobs(testing_async_session_local, dispatcher)

    assert result == MemoryJobSweepResult(
        enqueued=(orphaned_processing_id, expired_pending_id, expired_processing_id),
        cleared=0,
        failed=(),
    )
    assert dispatcher.jobs == [orphaned_processing_id, expired_pending_id, expired_processing_id]


async def test_sweep_clears_expired_idle_claims_without_enqueuing(
    async_test_db: AsyncSession,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    group_id, [ch1, ch2] = await _setup_group_and_chapters(async_test_db)

    completed_expired_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.COMPLETED, ch2: JobStatus.COMPLETED},
        claim_expires_offset=-timedelta(seconds=15),
    )
    failed_expired_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.COMPLETED, ch2: JobStatus.FAILED},
        claim_expires_offset=-timedelta(seconds=5),
    )
    active_idle_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.COMPLETED, ch2: JobStatus.COMPLETED},
        claim_expires_offset=timedelta(minutes=2),
    )

    dispatcher = RecordingMemoryAgentDispatcher()
    result = await sweep_memory_jobs(testing_async_session_local, dispatcher)

    assert result == MemoryJobSweepResult(enqueued=(), cleared=2, failed=())
    assert dispatcher.jobs == []

    async_test_db.expunge_all()
    for job_id in (completed_expired_id, failed_expired_id):
        job = await async_test_db.get(MemoryJob, job_id)
        assert job is not None
        assert job.claim_token is None
        assert job.claim_expires_at is None
    active_job = await async_test_db.get(MemoryJob, active_idle_id)
    assert active_job is not None
    assert active_job.claim_token is not None
    assert active_job.claim_expires_at is not None


async def test_sweep_logs_and_continues_when_one_enqueue_fails(
    async_test_db: AsyncSession,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    group_id, [ch1, ch2] = await _setup_group_and_chapters(async_test_db)

    failing_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.PROCESSING, ch2: JobStatus.PENDING},
        claim_expires_offset=-timedelta(seconds=60),
    )
    succeeding_id = await _create_job_with_state(
        async_test_db,
        group_id,
        {ch1: JobStatus.PENDING, ch2: JobStatus.PENDING},
        claim_expires_offset=-timedelta(seconds=10),
    )

    class FlakyMemoryAgentDispatcher:
        def __init__(self) -> None:
            self.jobs: list[uuid.UUID] = []

        async def aenqueue_job(self, memory_job_id: uuid.UUID) -> None:
            if memory_job_id == failing_id:
                raise MemoryAgentEnqueueFailedException("broker timeout")
            self.jobs.append(memory_job_id)

        async def aenqueue_task(self, memory_job_id: uuid.UUID, chapter_id: uuid.UUID, stage_num: int = 0) -> None:
            raise NotImplementedError

    dispatcher = FlakyMemoryAgentDispatcher()
    with caplog.at_level(logging.ERROR, logger="src.memory.agent.sweeper"):
        result = await sweep_memory_jobs(testing_async_session_local, dispatcher)

    assert result == MemoryJobSweepResult(enqueued=(succeeding_id,), cleared=0, failed=(failing_id,))
    assert dispatcher.jobs == [succeeding_id]
    assert str(failing_id) in caplog.text
