"""Batch memory retrieval for translation preparation."""

from collections.abc import Iterator, Sequence
from uuid import UUID

from sqlalchemy import and_, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.memory.models import Memory as MemoryRow
from src.memory.models import MemoryGroup
from src.memory.schemas import Memory
from src.memory.types import MemoryType, PluginName, ReviewStatus
from src.translations.models import TranslationJob
from src.translations.records import MemoriesRecord

MAX_LOADED_SUMMARIES_PER_CHAPTER = 10


async def fetch_batch_memory_rows(
    db: AsyncSession,
    *,
    job_id: UUID,
    min_chapter_num: int,
    max_chapter_num: int,
    memory_group_id: UUID,
    plugin_names: list[PluginName] | None = None,
    memory_types: list[MemoryType] | None = None,
    exclude_current_chapter: bool = True,
) -> list[MemoryRow]:
    if plugin_names == [] or memory_types == []:
        return []
    conditions = [
        MemoryRow.memory_group_id == memory_group_id,
        select(MemoryGroup.memory_group_id)
        .join(TranslationJob, TranslationJob.novel_id == MemoryGroup.novel_id)
        .where(
            TranslationJob.job_id == job_id,
            MemoryGroup.memory_group_id == MemoryRow.memory_group_id,
        )
        .exists(),
        MemoryRow.memory_start_num < max_chapter_num
        if exclude_current_chapter
        else MemoryRow.memory_start_num <= max_chapter_num,
        or_(MemoryRow.memory_end_num.is_(None), MemoryRow.memory_end_num > min_chapter_num),
        MemoryRow.memory_review_status != ReviewStatus.REJECTED,
    ]
    if plugin_names is not None:
        conditions.append(MemoryRow.plugin_name.in_(plugin_names))
    if memory_types is not None:
        conditions.append(MemoryRow.memory_type.in_(memory_types))

    prior_summary = and_(
        MemoryRow.memory_type == MemoryType.SUMMARY,
        MemoryRow.memory_start_num < min_chapter_num
        if exclude_current_chapter
        else MemoryRow.memory_start_num <= min_chapter_num,
    )
    other_memories = select(MemoryRow).where(*conditions, ~prior_summary)
    prior_summaries = (
        select(MemoryRow)
        .where(*conditions, prior_summary)
        .order_by(MemoryRow.memory_start_num.desc(), MemoryRow.memory_id)
        .limit(MAX_LOADED_SUMMARIES_PER_CHAPTER)
    )
    combined = union_all(other_memories, prior_summaries).subquery()
    memory_alias = aliased(MemoryRow, combined)
    statement = select(memory_alias).order_by(
        memory_alias.memory_start_num.desc(),
        memory_alias.memory_id,
    )
    return list((await db.scalars(statement)).all())


def build_batch_memory_records(
    chapters: Sequence[tuple[UUID, int]],
    rows: Sequence[MemoryRow],
    *,
    exclude_current_chapter: bool = True,
    stream: str = "memories",
) -> Iterator[MemoriesRecord]:
    memories = [Memory.model_validate(row) for row in rows]
    for chapter_id, chapter_num in chapters:
        payload: list[Memory] = []
        summary_count = 0
        for memory in memories:
            if not (
                memory.memory_start_num < chapter_num
                if exclude_current_chapter
                else memory.memory_start_num <= chapter_num
            ):
                continue
            if memory.memory_end_num is not None and memory.memory_end_num <= chapter_num:
                continue
            if memory.memory_type == MemoryType.SUMMARY:
                if summary_count >= MAX_LOADED_SUMMARIES_PER_CHAPTER:
                    continue
                summary_count += 1
            payload.append(memory)
        yield MemoriesRecord(chapter_id=chapter_id, stream=stream, payload=payload)
