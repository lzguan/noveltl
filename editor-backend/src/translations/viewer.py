"""Bounded viewer reads; aggregate task progress in SQL, never load chapter rows."""

import logging
from typing import NamedTuple
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.models import User
from src.files.access import fetch_file
from src.files.dependencies import get_async_object_store
from src.files.models import StoredFile
from src.novels.models import Novel
from src.novels.permissions import novel_mod_access_select
from src.translations.jsonl import aiter_jsonl_lines, aiter_translation_records
from src.translations.models import (
    TranslationBatch,
    TranslationChapterOutput,
    TranslationJob,
    TranslationJobChapter,
    TranslationStage,
    TranslationTask,
    TranslationTaskFailure,
)
from src.translations.records import FailureErrorEntry
from src.translations.schemas import (
    TranslationBatchDetail,
    TranslationBatchPage,
    TranslationJobPage,
    TranslationJobSummary,
    TranslationProgress,
    TranslationStageRead,
    TranslationTaskFailureErrorEntry,
    TranslationTaskFailureRead,
    TranslationTaskFailuresRead,
    TranslationTaskRead,
)
from src.translations.service import TranslationNotFoundError, get_job
from src.translations.tasks.retry import CANCELLED_ERROR
from src.translations.types import TranslationTaskStatus as State

logger = logging.getLogger(__name__)


class _ChapterCounts(NamedTuple):
    total: int
    staged: int


_ZERO_COUNTS = _ChapterCounts(0, 0)


async def _summaries(db: AsyncSession, jobs: list[TranslationJob]) -> list[TranslationJobSummary]:
    if not jobs:
        return []
    ids = [job.job_id for job in jobs]
    task = TranslationTask
    unfinished = task.status != State.COMPLETE
    failed = and_(unfinished, task.failed_at.is_not(None))
    live = and_(unfinished, task.claim_token.is_not(None), task.claim_expires_at > func.now())
    batches = (
        select(
            TranslationBatch.job_id,
            func.count(task.task_id).label("total"),
            func.count(task.task_id).filter(task.status == State.COMPLETE).label("completed"),
            func.count(task.task_id).filter(failed).label("failed"),
            func.count(task.task_id).filter(and_(failed, task.error == CANCELLED_ERROR)).label("cancelled"),
            func.count(task.task_id).filter(live).label("live"),
            func.count(task.task_id)
            .filter(and_(unfinished, or_(live, task.status == State.PROCESSING)))
            .label("active"),
            func.count(task.task_id)
            .filter(and_(TranslationStage.stage_num == 0, task.status == State.READY))
            .label("ready"),
        )
        .select_from(TranslationBatch)
        .outerjoin(task, task.batch_id == TranslationBatch.batch_id)
        .outerjoin(TranslationStage, TranslationStage.stage_id == task.stage_id)
        .where(TranslationBatch.job_id.in_(ids))
        .group_by(TranslationBatch.job_id, TranslationBatch.batch_id)
        .subquery()
    )
    b = batches.c
    incomplete = b.completed < b.total
    recoverable = and_(incomplete, b.live == 0)
    query = select(
        b.job_id,
        func.sum(b.total).label("total_tasks"),
        func.sum(b.completed).label("completed_tasks"),
        func.count().label("total_batches"),
        func.count().filter(and_(b.total > 0, b.completed == b.total)).label("completed_batches"),
        func.count().filter(b.failed > b.cancelled).label("failed_batches"),
        func.count().filter(and_(b.failed > 0, b.failed == b.cancelled)).label("cancelled_batches"),
        func.count().filter(and_(b.failed == 0, b.active > 0)).label("active_batches"),
        func.count().filter(and_(recoverable, b.failed == 0, b.ready > 0)).label("startable_batches"),
        func.count().filter(and_(recoverable, b.failed == 0)).label("resumable_batches"),
        func.count().filter(and_(recoverable, b.failed > 0)).label("retryable_batches"),
    ).group_by(b.job_id)
    progress = {row["job_id"]: TranslationProgress.model_validate(row) for row in (await db.execute(query)).mappings()}
    stages: dict[UUID, list[TranslationStageRead]] = {job_id: [] for job_id in ids}
    for stage in await db.scalars(
        select(TranslationStage).where(TranslationStage.job_id.in_(ids)).order_by(TranslationStage.stage_num)
    ):
        stages[stage.job_id].append(TranslationStageRead.model_validate(stage))
    chapter_counts = {
        job_id: _ChapterCounts(expected, staged)
        for job_id, expected, staged in (
            await db.execute(
                select(
                    TranslationJobChapter.job_id,
                    func.count(func.distinct(TranslationJobChapter.chapter_id)),
                    func.count(func.distinct(TranslationChapterOutput.chapter_id)),
                )
                .outerjoin(
                    TranslationChapterOutput,
                    and_(
                        TranslationChapterOutput.job_id == TranslationJobChapter.job_id,
                        TranslationChapterOutput.chapter_id == TranslationJobChapter.chapter_id,
                    ),
                )
                .where(TranslationJobChapter.job_id.in_(ids))
                .group_by(TranslationJobChapter.job_id)
            )
        ).all()
    }
    return [
        TranslationJobSummary(
            job_id=job.job_id,
            config=job.config,
            stages=stages[job.job_id],
            progress=progress.get(job.job_id, TranslationProgress()),
            staged_chapter_count=chapter_counts.get(job.job_id, _ZERO_COUNTS).staged,
            chapter_count=chapter_counts.get(job.job_id, _ZERO_COUNTS).total,
        )
        for job in jobs
    ]


async def list_translation_jobs(
    db: AsyncSession, user: User, novel_id: UUID, *, offset: int, limit: int
) -> TranslationJobPage:
    if (
        await db.scalar(
            novel_mod_access_select(select(Novel.novel_id).where(Novel.novel_id == novel_id), user, edit_only=True)
        )
        is None
    ):
        raise TranslationNotFoundError("Novel not found")
    scope = TranslationJob.novel_id == novel_id
    total = await db.scalar(select(func.count()).select_from(TranslationJob).where(scope)) or 0
    # Jobs currently have no creation timestamp. UUID order is stable, not chronological.
    jobs = list(
        await db.scalars(
            select(TranslationJob).where(scope).order_by(TranslationJob.job_id).offset(offset).limit(limit)
        )
    )
    return TranslationJobPage(items=await _summaries(db, jobs), total=total)


async def read_translation_batches(
    db: AsyncSession, user: User, job_id: UUID, *, offset: int, limit: int
) -> TranslationBatchPage:
    job = await get_job(db, user, job_id)
    observed_at = (await db.execute(select(func.now()))).scalar_one()
    summary = (await _summaries(db, [job]))[0]
    batches = list(
        await db.scalars(
            select(TranslationBatch)
            .where(TranslationBatch.job_id == job_id)
            .order_by(TranslationBatch.batch_num)
            .offset(offset)
            .limit(limit)
        )
    )
    tasks: dict[UUID, list[TranslationTaskRead]] = {batch.batch_id: [] for batch in batches}
    batch_counts: dict[UUID, _ChapterCounts] = {}
    if tasks:
        for task in await db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationTask.batch_id.in_(tasks))
            .order_by(TranslationStage.stage_num)
        ):
            tasks[task.batch_id].append(TranslationTaskRead.model_validate(task))
        batch_counts = {
            batch_id: _ChapterCounts(chapter_count, staged_count)
            for batch_id, chapter_count, staged_count in (
                await db.execute(
                    select(
                        TranslationJobChapter.batch_id,
                        func.count(func.distinct(TranslationJobChapter.chapter_id)),
                        func.count(func.distinct(TranslationChapterOutput.chapter_id)),
                    )
                    .outerjoin(
                        TranslationChapterOutput,
                        and_(
                            TranslationChapterOutput.job_id == TranslationJobChapter.job_id,
                            TranslationChapterOutput.chapter_id == TranslationJobChapter.chapter_id,
                        ),
                    )
                    .where(
                        TranslationJobChapter.job_id == job_id,
                        TranslationJobChapter.batch_id.in_(tasks),
                    )
                    .group_by(TranslationJobChapter.batch_id)
                )
            ).all()
        }
    return TranslationBatchPage(
        job=summary,
        total=summary.progress.total_batches,
        observed_at=observed_at,
        items=[
            TranslationBatchDetail(
                batch_id=batch.batch_id,
                batch_num=batch.batch_num,
                tasks=tasks[batch.batch_id],
                chapter_count=batch_counts.get(batch.batch_id, _ZERO_COUNTS).total,
                staged_chapter_count=batch_counts.get(batch.batch_id, _ZERO_COUNTS).staged,
            )
            for batch in batches
        ],
    )


def _parse_failure_error_entry(line: bytes, chapter_nums_by_id: dict[UUID, int]) -> TranslationTaskFailureErrorEntry:
    try:
        stored = FailureErrorEntry.model_validate_json(line)
    except ValidationError:
        return TranslationTaskFailureErrorEntry(source="unknown", raw=line.decode("utf-8", errors="replace"))
    return TranslationTaskFailureErrorEntry(
        source=stored.source,
        chapter_id=stored.chapter_id,
        chapter_num=chapter_nums_by_id.get(stored.chapter_id) if stored.chapter_id is not None else None,
        stream=stored.stream,
        code=stored.code,
        error=stored.error,
        raw=stored.raw,
    )


async def read_translation_task_failures(
    db: AsyncSession, user: User, job_id: UUID, task_id: UUID
) -> TranslationTaskFailuresRead:
    await get_job(db, user, job_id)
    batch_id = await db.scalar(
        select(TranslationTask.batch_id)
        .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
        .where(TranslationTask.task_id == task_id, TranslationStage.job_id == job_id)
    )
    if batch_id is None:
        raise TranslationNotFoundError("Translation task not found")

    failure_rows = list(
        await db.scalars(
            select(TranslationTaskFailure)
            .where(TranslationTaskFailure.task_id == task_id)
            .order_by(TranslationTaskFailure.attempt_num)
        )
    )
    if not failure_rows:
        return TranslationTaskFailuresRead(task_id=task_id, failures=[])

    chapter_nums_by_id = {
        chapter_id: chapter_num
        for chapter_id, chapter_num in (
            await db.execute(
                select(TranslationJobChapter.chapter_id, TranslationJobChapter.chapter_num).where(
                    TranslationJobChapter.job_id == job_id,
                    TranslationJobChapter.batch_id == batch_id,
                )
            )
        ).all()
    }
    file_ids = {
        file_id
        for row in failure_rows
        for file_id in (row.partial_output_file_id, row.error_file_id)
        if file_id is not None
    }
    files_by_id: dict[UUID, StoredFile] = {}
    if file_ids:
        for stored_file in await db.scalars(select(StoredFile).where(StoredFile.file_id.in_(file_ids))):
            files_by_id[stored_file.file_id] = stored_file
            db.expunge(stored_file)

    snapshots = [
        (
            row.failure_id,
            row.attempt_num,
            row.created_at,
            row.provider_batch_id,
            row.error,
            row.partial_output_file_id,
            row.error_file_id,
        )
        for row in failure_rows
    ]
    await db.commit()

    store = get_async_object_store()
    failures: list[TranslationTaskFailureRead] = []
    for failure_id, attempt_num, created_at, provider_batch_id, error, partial_file_id, error_file_id in snapshots:
        salvaged_nums: set[int] = set()
        errors: list[TranslationTaskFailureErrorEntry] = []

        if partial_file_id is not None and (partial_file := files_by_id.get(partial_file_id)) is not None:
            try:
                async for record in aiter_translation_records(fetch_file(store, partial_file)):
                    chapter_num = chapter_nums_by_id.get(record.chapter_id)
                    if chapter_num is not None:
                        salvaged_nums.add(chapter_num)
            except Exception as exc:
                logger.warning(
                    "Failed to read partial output file task_id=%s attempt=%s file_id=%s: %s",
                    task_id,
                    attempt_num,
                    partial_file_id,
                    exc,
                )

        if error_file_id is not None and (error_file := files_by_id.get(error_file_id)) is not None:
            try:
                async for line in aiter_jsonl_lines(fetch_file(store, error_file)):
                    errors.append(_parse_failure_error_entry(line, chapter_nums_by_id))
            except Exception as exc:
                logger.warning(
                    "Failed to read failure error file task_id=%s attempt=%s file_id=%s: %s",
                    task_id,
                    attempt_num,
                    error_file_id,
                    exc,
                )
                errors.append(
                    TranslationTaskFailureErrorEntry(
                        source="storage_error",
                        error=f"Failed to read archived error file: {exc}",
                    )
                )

        failures.append(
            TranslationTaskFailureRead(
                failure_id=failure_id,
                attempt_num=attempt_num,
                created_at=created_at,
                provider_batch_id=provider_batch_id,
                error=error,
                salvaged_chapter_nums=sorted(salvaged_nums),
                errors=errors,
            )
        )

    return TranslationTaskFailuresRead(task_id=task_id, failures=failures)
