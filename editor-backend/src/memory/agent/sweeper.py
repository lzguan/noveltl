import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.memory.agent.dispatch.dispatcher import MemoryAgentDispatcher
from src.memory.models import MemoryChapterTask, MemoryJob
from src.memory.types import JobStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MemoryJobSweepResult:
    enqueued: tuple[uuid.UUID, ...]
    cleared: int
    failed: tuple[uuid.UUID, ...]


async def find_abandoned_memory_job_ids(
    db: AsyncSession,
    *,
    limit: int | None = None,
) -> list[uuid.UUID]:
    now = func.clock_timestamp()
    has_runnable_task = (
        select(MemoryChapterTask.memory_job_id)
        .where(
            MemoryChapterTask.memory_job_id == MemoryJob.memory_job_id,
            MemoryChapterTask.task_status.in_((JobStatus.PENDING, JobStatus.PROCESSING)),
        )
        .exists()
    )
    has_processing_task = (
        select(MemoryChapterTask.memory_job_id)
        .where(
            MemoryChapterTask.memory_job_id == MemoryJob.memory_job_id,
            MemoryChapterTask.task_status == JobStatus.PROCESSING,
        )
        .exists()
    )
    query = (
        select(MemoryJob.memory_job_id)
        .where(
            or_(
                and_(
                    MemoryJob.claim_token.is_not(None),
                    MemoryJob.claim_expires_at <= now,
                    has_runnable_task,
                ),
                and_(
                    MemoryJob.claim_token.is_(None),
                    has_processing_task,
                ),
            )
        )
        .order_by(MemoryJob.claim_expires_at.asc().nulls_first(), MemoryJob.memory_job_id.asc())
    )
    if limit is not None:
        query = query.limit(limit)
    return list((await db.execute(query)).scalars())


async def clear_expired_idle_claims(db: AsyncSession) -> int:
    has_runnable_task = (
        select(MemoryChapterTask.memory_job_id)
        .where(
            MemoryChapterTask.memory_job_id == MemoryJob.memory_job_id,
            MemoryChapterTask.task_status.in_((JobStatus.PENDING, JobStatus.PROCESSING)),
        )
        .exists()
    )
    cleared_ids = (
        (
            await db.execute(
                update(MemoryJob)
                .where(
                    MemoryJob.claim_token.is_not(None),
                    MemoryJob.claim_expires_at <= func.clock_timestamp(),
                    ~has_runnable_task,
                )
                .values(claim_token=None, claim_expires_at=None)
                .returning(MemoryJob.memory_job_id)
            )
        )
        .scalars()
        .all()
    )
    if not cleared_ids:
        await db.rollback()
        return 0
    await db.commit()
    return len(cleared_ids)


async def sweep_memory_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    dispatcher: MemoryAgentDispatcher,
    *,
    limit: int | None = None,
) -> MemoryJobSweepResult:
    async with session_factory() as db:
        cleared = await clear_expired_idle_claims(db)
        job_ids = await find_abandoned_memory_job_ids(db, limit=limit)
    enqueued: list[uuid.UUID] = []
    failed: list[uuid.UUID] = []
    for job_id in job_ids:
        try:
            await dispatcher.aenqueue_job(job_id)
        except Exception:
            logger.exception("Failed to redispatch abandoned memory job job_id=%s", job_id)
            failed.append(job_id)
        else:
            enqueued.append(job_id)
    if enqueued or cleared or failed:
        logger.info(
            "Memory job sweep finished enqueued=%s cleared=%s failed=%s",
            len(enqueued),
            cleared,
            len(failed),
        )
    return MemoryJobSweepResult(enqueued=tuple(enqueued), cleared=cleared, failed=tuple(failed))
