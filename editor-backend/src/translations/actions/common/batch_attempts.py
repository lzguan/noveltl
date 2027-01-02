import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.files.access import get_file
from src.files.async_storage import AsyncObjectStore
from src.files.models import StoredFile
from src.translations.actions.actions import ActionTaskContext
from src.translations.actions.common.files import fetch_stored_file
from src.translations.clients.batch_jobs import (
    BatchJobClient,
    BatchJobComplete,
    BatchJobFailed,
    BatchJobId,
    BatchJobPending,
)
from src.translations.jsonl import aiter_translation_records
from src.translations.models import TranslationTaskAttempt
from src.translations.records import TranslationRecord

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskAttemptWithOutput:
    attempt_id: UUID
    attempt_num: int
    request_file_id: UUID | None
    provider_batch_id: str | None
    provider_output_id: str | None
    provider_batch_error: str | None
    error_file_id: UUID | None
    error: str | None
    attempt_output_file: StoredFile | None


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


async def load_task_attempts_with_outputs(context: ActionTaskContext) -> tuple[TaskAttemptWithOutput, ...]:
    rows = (
        await context.db.execute(
            select(
                TranslationTaskAttempt.attempt_id,
                TranslationTaskAttempt.attempt_num,
                TranslationTaskAttempt.request_file_id,
                TranslationTaskAttempt.provider_batch_id,
                TranslationTaskAttempt.provider_output_id,
                TranslationTaskAttempt.provider_batch_error,
                TranslationTaskAttempt.error_file_id,
                TranslationTaskAttempt.error,
                StoredFile,
            )
            .outerjoin(StoredFile, StoredFile.file_id == TranslationTaskAttempt.attempt_output_file_id)
            .where(TranslationTaskAttempt.task_id == context.task.task_id)
            .order_by(TranslationTaskAttempt.attempt_num)
        )
    ).all()
    await context.db.commit()
    return tuple(
        TaskAttemptWithOutput(
            attempt_id,
            attempt_num,
            request_file_id,
            provider_batch_id,
            provider_output_id,
            provider_batch_error,
            error_file_id,
            error,
            stored_file,
        )
        for (
            attempt_id,
            attempt_num,
            request_file_id,
            provider_batch_id,
            provider_output_id,
            provider_batch_error,
            error_file_id,
            error,
            stored_file,
        ) in rows
    )


async def iter_attempt_records(
    store: AsyncObjectStore, attempts: Sequence[TaskAttemptWithOutput]
) -> AsyncIterator[TranslationRecord]:
    for attempt in attempts:
        if attempt.attempt_output_file is not None:
            async for record in aiter_translation_records(fetch_stored_file(store, attempt.attempt_output_file)):
                yield record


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

    job_id = await client.create_batch_job(fetch_stored_file(store, stored_file))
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


async def poll_batch_attempt(
    context: ActionTaskContext,
    *,
    client: BatchJobClient,
) -> bool:
    attempt = await load_latest_attempt(context.db, context.task.task_id)
    if attempt is None or attempt.provider_batch_id is None:
        raise ValueError("Polling requires a provider batch ID")
    attempt_id = attempt.attempt_id
    attempt_num = attempt.attempt_num
    provider_batch_id = attempt.provider_batch_id
    await context.db.commit()

    result = await client.poll_batch_job(BatchJobId(provider_batch_id))
    match result:
        case BatchJobPending():
            return False
        case BatchJobComplete(output_id=output_id):
            if not output_id:
                raise ValueError("Batch client returned an empty output ID")
            await context.db.execute(
                update(TranslationTaskAttempt)
                .where(TranslationTaskAttempt.attempt_id == attempt_id)
                .values(provider_output_id=output_id, provider_batch_error=None)
            )
            logger.info(
                "Batch ready task_id=%s attempt_num=%s provider_batch_id=%s provider_output_id=%s",
                context.task.task_id,
                attempt_num,
                provider_batch_id,
                output_id,
            )
            return True
        case BatchJobFailed(error=error):
            await context.db.execute(
                update(TranslationTaskAttempt)
                .where(TranslationTaskAttempt.attempt_id == attempt_id)
                .values(provider_output_id=None, provider_batch_error=error)
            )
            logger.warning(
                "Batch failed at provider task_id=%s attempt_num=%s provider_batch_id=%s error=%s",
                context.task.task_id,
                attempt_num,
                provider_batch_id,
                error,
            )
            return True
