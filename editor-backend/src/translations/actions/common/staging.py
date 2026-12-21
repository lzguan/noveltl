from collections.abc import Callable
from functools import wraps
from typing import overload

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.files.access import fetch_file, get_file
from src.files.dependencies import get_async_object_store
from src.novels.constants import MAX_CHAPTER_TITLE_LEN
from src.translations.actions.actions import UNSET, ActionCallback, ActionTaskContext, TaskUpdate
from src.translations.jsonl import aiter_translation_records
from src.translations.models import TranslationChapterOutput, TranslationStage
from src.translations.records import ChapterRecord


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
                {
                    "job_id": stage_row.job_id,
                    "stage_id": stage_row.stage_id,
                    "chapter_id": record.chapter_id,
                    "translated_title": (
                        trimmed[:MAX_CHAPTER_TITLE_LEN].rstrip()
                        if record.title and (trimmed := " ".join(record.title.split()))
                        else None
                    ),
                    "translated_text": record.payload,
                }
                async for record in aiter_translation_records(fetch_file(store, stored_file))
                if isinstance(record, ChapterRecord) and record.stream == stream
            ]
            if not rows:
                return patch

            stmt = pg_insert(TranslationChapterOutput).values(rows)
            stmt = stmt.on_conflict_do_update(
                index_elements=[TranslationChapterOutput.stage_id, TranslationChapterOutput.chapter_id],
                set_={
                    "translated_title": stmt.excluded.translated_title,
                    "translated_text": stmt.excluded.translated_text,
                    "updated_at": func.now(),
                },
            )
            await context.db.execute(stmt)
            return patch

        return wrapped

    return decorate(callback) if callback is not None else decorate
