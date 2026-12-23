# Shared translation read helpers; long-term module naming/organization is undecided.

from collections.abc import Collection, Sequence
from typing import Literal, overload
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.translations.models import TranslationChapterOutput, TranslationJobChapter, TranslationStage, TranslationTask


@overload
async def stages_with_staged_counts(
    db: AsyncSession,
    job_ids: Sequence[UUID],
    *,
    action: Literal["translate"],
) -> dict[UUID, list[tuple[TranslationStage, int]]]: ...


@overload
async def stages_with_staged_counts(
    db: AsyncSession,
    job_ids: Sequence[UUID],
    *,
    action: str | None = None,
) -> dict[UUID, list[tuple[TranslationStage, int | None]]]: ...


async def stages_with_staged_counts(
    db: AsyncSession,
    job_ids: Sequence[UUID],
    *,
    action: str | None = None,
) -> dict[UUID, list[tuple[TranslationStage, int]]] | dict[UUID, list[tuple[TranslationStage, int | None]]]:
    if not job_ids:
        return {}
    query = (
        select(TranslationStage, func.count(TranslationChapterOutput.chapter_id))
        .outerjoin(TranslationChapterOutput, TranslationChapterOutput.stage_id == TranslationStage.stage_id)
        .where(TranslationStage.job_id.in_(job_ids))
        .group_by(TranslationStage.stage_id)
        .order_by(TranslationStage.job_id, TranslationStage.stage_num)
    )
    if action is not None:
        query = query.where(TranslationStage.action == action)
    rows = (await db.execute(query)).all()
    if action == "translate":
        translate_grouped: dict[UUID, list[tuple[TranslationStage, int]]] = {job_id: [] for job_id in job_ids}
        for stage, count in rows:
            translate_grouped[stage.job_id].append((stage, count))
        return translate_grouped
    grouped: dict[UUID, list[tuple[TranslationStage, int | None]]] = {job_id: [] for job_id in job_ids}
    for stage, count in rows:
        grouped[stage.job_id].append((stage, count if stage.action == "translate" else None))
    return grouped


async def tasks_with_staged_counts(
    db: AsyncSession,
    job_id: UUID,
    *,
    batch_ids: Collection[UUID] | None = None,
) -> list[tuple[TranslationTask, int | None]]:
    if batch_ids is not None and not batch_ids:
        return []
    staged_query = (
        select(
            TranslationJobChapter.batch_id,
            TranslationChapterOutput.stage_id,
            func.count(TranslationChapterOutput.chapter_id).label("staged_count"),
        )
        .join(
            TranslationJobChapter,
            and_(
                TranslationJobChapter.job_id == TranslationChapterOutput.job_id,
                TranslationJobChapter.chapter_id == TranslationChapterOutput.chapter_id,
            ),
        )
        .where(TranslationChapterOutput.job_id == job_id)
        .group_by(TranslationJobChapter.batch_id, TranslationChapterOutput.stage_id)
    )
    if batch_ids is not None:
        staged_query = staged_query.where(TranslationJobChapter.batch_id.in_(batch_ids))
    staged = staged_query.subquery()

    query = (
        select(TranslationTask, TranslationStage.action, func.coalesce(staged.c.staged_count, 0))
        .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
        .outerjoin(
            staged,
            and_(
                staged.c.batch_id == TranslationTask.batch_id,
                staged.c.stage_id == TranslationTask.stage_id,
            ),
        )
        .where(TranslationStage.job_id == job_id)
        .order_by(TranslationTask.batch_id, TranslationStage.stage_num)
    )
    if batch_ids is not None:
        query = query.where(TranslationTask.batch_id.in_(batch_ids))
    rows = (await db.execute(query)).all()
    return [(task, count if action == "translate" else None) for task, action, count in rows]


async def job_chapter_counts(db: AsyncSession, job_ids: Sequence[UUID]) -> dict[UUID, int]:
    if not job_ids:
        return {}
    rows = (
        await db.execute(
            select(TranslationJobChapter.job_id, func.count(TranslationJobChapter.chapter_id))
            .where(TranslationJobChapter.job_id.in_(job_ids))
            .group_by(TranslationJobChapter.job_id)
        )
    ).all()
    return {job_id: count for job_id, count in rows}


async def batch_chapter_counts(db: AsyncSession, job_id: UUID, batch_ids: Collection[UUID]) -> dict[UUID, int]:
    if not batch_ids:
        return {}
    rows = (
        await db.execute(
            select(TranslationJobChapter.batch_id, func.count(TranslationJobChapter.chapter_id))
            .where(
                TranslationJobChapter.job_id == job_id,
                TranslationJobChapter.batch_id.in_(batch_ids),
            )
            .group_by(TranslationJobChapter.batch_id)
        )
    ).all()
    return {batch_id: count for batch_id, count in rows}
