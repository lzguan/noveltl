import logging
from uuid import UUID

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.files.access import fetch_file, get_file
from src.files.async_storage import AsyncObjectStore
from src.translations.actions.actions import ActionTaskContext
from src.translations.clients.batch_jobs import BatchJobClient
from src.translations.models import TranslationTaskAttempt

logger = logging.getLogger(__name__)


async def create_batch_attempt(db: AsyncSession, task_id: UUID, *, request_file_id: UUID) -> int:
    next_attempt_num = (
        select(func.coalesce(func.max(TranslationTaskAttempt.attempt_num), 0) + 1)
        .where(TranslationTaskAttempt.task_id == task_id)
        .scalar_subquery()
    )
    return (
        await db.execute(
            insert(TranslationTaskAttempt)
            .values(
                task_id=task_id,
                attempt_num=next_attempt_num,
                request_file_id=request_file_id,
            )
            .returning(TranslationTaskAttempt.attempt_num)
        )
    ).scalar_one()


async def load_latest_attempt(db: AsyncSession, task_id: UUID) -> TranslationTaskAttempt | None:
    return await db.scalar(
        select(TranslationTaskAttempt)
        .where(TranslationTaskAttempt.task_id == task_id)
        .order_by(TranslationTaskAttempt.attempt_num.desc())
        .limit(1)
    )


async def load_task_attempts(db: AsyncSession, task_id: UUID) -> list[TranslationTaskAttempt]:
    return list(
        await db.scalars(
            select(TranslationTaskAttempt)
            .where(TranslationTaskAttempt.task_id == task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    )


async def submit_batch_attempt(
    context: ActionTaskContext,
    *,
    client: BatchJobClient,
    store: AsyncObjectStore,
) -> None:
    attempt = await load_latest_attempt(context.db, context.task.task_id)
    if attempt is None or attempt.request_file_id is None:
        raise ValueError("Submission requires a prepared request file")
    if attempt.provider_batch_id is not None:
        return

    attempt_id = attempt.attempt_id
    attempt_num = attempt.attempt_num
    stored_file = await get_file(context.db, attempt.request_file_id)
    await context.db.commit()

    job_id = await client.create_batch_job(fetch_file(store, stored_file))
    if not job_id:
        raise ValueError("Batch client returned an empty job ID")

    await context.db.execute(
        update(TranslationTaskAttempt)
        .where(TranslationTaskAttempt.attempt_id == attempt_id)
        .values(provider_batch_id=job_id)
    )
    logger.info(
        "Batch submitted task_id=%s attempt_num=%s provider_batch_id=%s",
        context.task.task_id,
        attempt_num,
        job_id,
    )
