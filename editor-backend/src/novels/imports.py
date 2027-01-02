import uuid
from collections.abc import Sequence
from typing import Literal, Self, assert_never

import psycopg
from psycopg.errors import DataError as PsycopgDataError
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import Field, model_validator
from sqlalchemy import DateTime, Integer, any_, cast, func, literal, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.models import User
from src.exceptions import InsufficientPermissionsException
from src.novels.constants import MAX_CHAPTER_TITLE_LEN
from src.novels.exceptions import ChapterNumDuplicateException, NovelNotFoundException
from src.novels.models import Chapter, ChapterContent
from src.novels.permissions import chapter_mod_access_insert
from src.schemas import Model

ChapterUploadConflictMode = Literal["error", "skip", "replace"]

_COPY_CHAPTERS_SQL = (
    "COPY chapters (chapter_id, novel_id, chapter_num, chapter_title, created_at, updated_at) "
    "FROM STDIN (FORMAT BINARY)"
)
_COPY_CHAPTERS_TYPES = ["uuid", "uuid", "int4", "varchar", "timestamp", "timestamp"]

_COPY_CONTENTS_SQL = (
    "COPY chapter_contents (chapter_id, chapter_content_text, chapter_content_version, created_at, updated_at) "
    "FROM STDIN (FORMAT BINARY)"
)
_COPY_CONTENTS_TYPES = ["uuid", "text", "int4", "timestamp", "timestamp"]

_UPDATE_REPLACED_TITLES_SQL = (
    "UPDATE chapters AS c "
    "SET chapter_title = v.chapter_title, updated_at = %s "
    "FROM unnest(%s::uuid[], %s::varchar[]) AS v(chapter_id, chapter_title) "
    "WHERE c.chapter_id = v.chapter_id"
)
_UPDATE_REPLACED_TIMESTAMPS_SQL = "UPDATE chapters SET updated_at = %s WHERE chapter_id = ANY(%s::uuid[])"


class ChapterUpload(Model):
    chapter_num: int
    chapter_title: str | None = Field(default=None, max_length=MAX_CHAPTER_TITLE_LEN)
    chapter_content_text: str


class BulkChapterUploadV1(Model):
    chapters: list[ChapterUpload] = Field(max_length=10000, min_length=1)

    @model_validator(mode="after")
    def _validate_unique_chapter_nums(self) -> Self:
        seen: set[int] = set()
        for chapter in self.chapters:
            if chapter.chapter_num in seen:
                raise ValueError(f"Duplicate chapter number {chapter.chapter_num} in upload.")
            seen.add(chapter.chapter_num)
        return self


async def upload_v1(
    db: AsyncSession,
    current_user: User,
    novel_id: uuid.UUID,
    request: BulkChapterUploadV1,
    *,
    on_conflict: ChapterUploadConflictMode = "error",
) -> Sequence[Chapter]:
    """
    Uploads multiple chapters to a novel in bulk.

    Args:
        db (AsyncSession): The database session.
        current_user (User): The currently authenticated user.
        novel_id (uuid.UUID): The ID of the novel to which chapters are being uploaded.
        request (BulkChapterUploadV1): The request object containing the chapters to upload.
        on_conflict (ChapterUploadConflictMode): How to handle chapter numbers that already exist in the novel.

    Raises:
        InsufficientPermissionsException: If the user does not have permission to upload chapters to this novel.
        NovelNotFoundException: If the specified novel does not exist.
        ChapterNumDuplicateException: If a chapter with the same number already exists for the novel in error mode
            or due to a concurrent write conflict.
        ValueError: If the chapter title is too long.
    """
    permission_q = chapter_mod_access_insert(select(cast(func.now(), DateTime)), current_user, novel_id)
    now = (await db.execute(permission_q)).scalar_one_or_none()
    if now is None:
        await db.rollback()
        raise InsufficientPermissionsException("You do not have permission to upload chapters to this novel.")

    new_chapters: list[tuple[Chapter, ChapterUpload]] = []
    replaced_chapters: list[tuple[Chapter, ChapterUpload, int]] = []
    replaced_with_title: list[Chapter] = []
    replaced_without_title: list[uuid.UUID] = []

    if on_conflict == "error":
        new_chapters = [
            (
                Chapter(
                    chapter_id=uuid.uuid4(),
                    novel_id=novel_id,
                    chapter_num=u.chapter_num,
                    chapter_title=u.chapter_title if u.chapter_title is not None else f"Chapter {u.chapter_num}",
                ),
                u,
            )
            for u in request.chapters
        ]
    elif on_conflict == "skip":
        upload_nums = [u.chapter_num for u in request.chapters]
        existing_nums = set(
            (
                await db.execute(
                    select(Chapter.chapter_num).where(
                        Chapter.novel_id == novel_id,
                        Chapter.chapter_num == any_(literal(upload_nums, ARRAY(Integer))),
                    )
                )
            )
            .scalars()
            .all()
        )
        new_chapters = [
            (
                Chapter(
                    chapter_id=uuid.uuid4(),
                    novel_id=novel_id,
                    chapter_num=u.chapter_num,
                    chapter_title=u.chapter_title if u.chapter_title is not None else f"Chapter {u.chapter_num}",
                ),
                u,
            )
            for u in request.chapters
            if u.chapter_num not in existing_nums
        ]
        if not new_chapters:
            await db.commit()
            return []
    elif on_conflict == "replace":
        upload_nums = [u.chapter_num for u in request.chapters]
        existing_rows = (
            await db.execute(
                select(
                    Chapter.chapter_num,
                    Chapter.chapter_id,
                    Chapter.chapter_title,
                    func.coalesce(func.max(ChapterContent.chapter_content_version), 0),
                )
                .outerjoin(ChapterContent, ChapterContent.chapter_id == Chapter.chapter_id)
                .where(
                    Chapter.novel_id == novel_id,
                    Chapter.chapter_num == any_(literal(upload_nums, ARRAY(Integer))),
                )
                .group_by(Chapter.chapter_id, Chapter.chapter_num, Chapter.chapter_title)
            )
        ).all()
        existing_by_num = {
            chapter_num: (chapter_id, chapter_title, max_version)
            for chapter_num, chapter_id, chapter_title, max_version in existing_rows
        }
        for u in request.chapters:
            existing = existing_by_num.get(u.chapter_num)
            if existing is None:
                new_chapters.append(
                    (
                        Chapter(
                            chapter_id=uuid.uuid4(),
                            novel_id=novel_id,
                            chapter_num=u.chapter_num,
                            chapter_title=u.chapter_title
                            if u.chapter_title is not None
                            else f"Chapter {u.chapter_num}",
                        ),
                        u,
                    )
                )
            else:
                chapter_id, existing_title, max_version = existing
                resolved_title = u.chapter_title if u.chapter_title is not None else existing_title
                chapter = Chapter(
                    chapter_id=chapter_id,
                    novel_id=novel_id,
                    chapter_num=u.chapter_num,
                    chapter_title=resolved_title,
                )
                replaced_chapters.append((chapter, u, max_version + 1))
                if u.chapter_title is not None:
                    replaced_with_title.append(chapter)
                else:
                    replaced_without_title.append(chapter_id)
    else:
        assert_never(on_conflict)

    try:
        conn = await db.connection()
        raw_conn = await conn.get_raw_connection()
        driver_conn = raw_conn.driver_connection
        if not isinstance(driver_conn, psycopg.AsyncConnection):
            raise TypeError(f"Expected psycopg AsyncConnection, got {type(driver_conn)!r}")

        async with driver_conn.cursor() as cur:
            if new_chapters:
                async with cur.copy(_COPY_CHAPTERS_SQL) as copy:
                    copy.set_types(_COPY_CHAPTERS_TYPES)
                    for chapter, _ in new_chapters:
                        await copy.write_row(
                            (
                                chapter.chapter_id,
                                novel_id,
                                chapter.chapter_num,
                                chapter.chapter_title,
                                now,
                                now,
                            )
                        )

            if replaced_with_title:
                await cur.execute(
                    _UPDATE_REPLACED_TITLES_SQL,
                    (
                        now,
                        [chapter.chapter_id for chapter in replaced_with_title],
                        [chapter.chapter_title for chapter in replaced_with_title],
                    ),
                )

            if replaced_without_title:
                await cur.execute(_UPDATE_REPLACED_TIMESTAMPS_SQL, (now, replaced_without_title))

            async with cur.copy(_COPY_CONTENTS_SQL) as copy:
                copy.set_types(_COPY_CONTENTS_TYPES)
                for chapter, upload in new_chapters:
                    await copy.write_row((chapter.chapter_id, upload.chapter_content_text, 1, now, now))
                for chapter, upload, next_version in replaced_chapters:
                    await copy.write_row((chapter.chapter_id, upload.chapter_content_text, next_version, now, now))

        await db.commit()
    except ForeignKeyViolation as e:
        await db.rollback()
        raise NovelNotFoundException from e
    except UniqueViolation as e:
        await db.rollback()
        raise ChapterNumDuplicateException from e
    except PsycopgDataError as e:
        await db.rollback()
        raise ValueError("Chapter title is too long") from e
    except Exception:
        await db.rollback()
        raise

    if on_conflict == "replace":
        affected = [chapter for chapter, _ in new_chapters] + [chapter for chapter, _, _ in replaced_chapters]
        affected.sort(key=lambda chapter: chapter.chapter_num)
        return affected

    return [chapter for chapter, _ in new_chapters]
