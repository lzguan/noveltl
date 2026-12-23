from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import wraps
from typing import overload
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.files.access import fetch_file, get_file
from src.files.dependencies import get_async_object_store
from src.novels.constants import MAX_CHAPTER_TITLE_LEN
from src.translations.actions.actions import (
    UNSET,
    ActionCallback,
    ActionTaskContext,
    TaskUpdate,
)
from src.translations.jsonl import aiter_translation_records
from src.translations.models import TranslationChapterOutput, TranslationStage
from src.translations.records import ChapterRecord


@dataclass(frozen=True)
class StagedChapterOutput:
    job_id: UUID
    stage_id: UUID
    chapter_id: UUID
    translated_title: str | None
    translated_text: str


def normalize_translated_title(raw: str | None) -> str | None:
    if not raw:
        return None
    normalized = " ".join(raw.split())
    if not normalized:
        return None
    if len(normalized) > MAX_CHAPTER_TITLE_LEN:
        return normalized[:MAX_CHAPTER_TITLE_LEN].rstrip()
    return normalized


def build_staged_chapter_output(job_id: UUID, stage_id: UUID, record: ChapterRecord) -> StagedChapterOutput:
    return StagedChapterOutput(
        job_id=job_id,
        stage_id=stage_id,
        chapter_id=record.chapter_id,
        translated_title=normalize_translated_title(record.title),
        translated_text=record.payload,
    )


async def upsert_staged_chapter_outputs(db: AsyncSession, rows: Sequence[StagedChapterOutput]) -> None:
    if not rows:
        return
    stmt = pg_insert(TranslationChapterOutput).values(
        [
            {
                "job_id": row.job_id,
                "stage_id": row.stage_id,
                "chapter_id": row.chapter_id,
                "translated_title": row.translated_title,
                "translated_text": row.translated_text,
            }
            for row in rows
        ]
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[
            TranslationChapterOutput.stage_id,
            TranslationChapterOutput.chapter_id,
        ],
        set_={
            "translated_title": stmt.excluded.translated_title,
            "translated_text": stmt.excluded.translated_text,
            "updated_at": func.now(),
        },
        where=(
            TranslationChapterOutput.translated_title.is_distinct_from(stmt.excluded.translated_title)
            | TranslationChapterOutput.translated_text.is_distinct_from(stmt.excluded.translated_text)
        ),
    )
    await db.execute(stmt)


@overload
def stage_chapter_outputs(
    callback: ActionCallback[TaskUpdate], *, stream: str = "chapter"
) -> ActionCallback[TaskUpdate]: ...


@overload
def stage_chapter_outputs(
    callback: None = None, *, stream: str = "chapter"
) -> Callable[[ActionCallback[TaskUpdate]], ActionCallback[TaskUpdate]]: ...


def stage_chapter_outputs(
    callback: ActionCallback[TaskUpdate] | None = None,
    *,
    stream: str = "chapter",
) -> ActionCallback[TaskUpdate] | Callable[[ActionCallback[TaskUpdate]], ActionCallback[TaskUpdate]]:
    def decorate(fn: ActionCallback[TaskUpdate]) -> ActionCallback[TaskUpdate]:
        @wraps(fn)
        async def wrapped(context: ActionTaskContext) -> TaskUpdate:
            patch = await fn(context)
            if patch.output_file_id is UNSET or patch.output_file_id is None:
                return patch
            output_file_id = patch.output_file_id

            stage_row = (
                await context.db.execute(
                    select(TranslationStage.stage_id, TranslationStage.job_id).where(
                        TranslationStage.stage_id == context.task.stage_id
                    )
                )
            ).one()
            stored_file = await get_file(context.db, output_file_id)
            await context.db.commit()

            store = get_async_object_store()
            rows = [
                build_staged_chapter_output(stage_row.job_id, stage_row.stage_id, record)
                async for record in aiter_translation_records(fetch_file(store, stored_file))
                if isinstance(record, ChapterRecord) and record.stream == stream
            ]
            await upsert_staged_chapter_outputs(context.db, rows)
            return patch

        return wrapped

    return decorate(callback) if callback is not None else decorate
