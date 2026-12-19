from typing import Any
from uuid import UUID

from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError, NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.models import User
from src.memory import service as memory_service
from src.memory.access import MemAccessContext
from src.memory.exceptions import (
    GlossaryTermAlreadyExistsException,
    GlossaryTermNotFoundException,
    MemoryGroupNotFoundException,
    MemoryNotFoundException,
)
from src.memory.models import Memory, MemoryGroup
from src.memory.permissions import memory_group_mod_access_select, memory_mod_access_select
from src.memory.plugins.glossary import access
from src.memory.plugins.glossary.access import GLOSSARY_PLUGIN_NAME, ContainsQuery
from src.memory.plugins.glossary.models import GlossaryAssociation, GlossaryTerm
from src.memory.plugins.glossary.permissions import (
    glossary_term_mod_access_delete,
    glossary_term_mod_access_select,
    glossary_term_mod_access_update,
)
from src.memory.plugins.glossary.schemas import (
    GlossaryMemory,
    GlossaryMemoryPage,
    GlossaryTermPage,
    GlossaryTermSummary,
)
from src.memory.plugins.glossary.schemas import (
    GlossaryTerm as GlossaryTermSchema,
)
from src.memory.plugins.glossary.types import TermKind
from src.memory.plugins.translations.models import TermTranslation
from src.memory.plugins.translations.schemas import TermTranslationRead
from src.memory.schemas import Memory as MemorySchema
from src.memory.types import Creator, MemoryType, ReviewStatus, Scope
from src.novels.exceptions import ChapterNotFoundException
from src.novels.models import Chapter, ChapterContent
from src.novels.service import query_latest_chapter_content_id


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _query_editable_group(db: AsyncSession, user: User, memory_group_id: UUID) -> MemoryGroup:
    query = memory_group_mod_access_select(
        select(MemoryGroup).where(MemoryGroup.memory_group_id == memory_group_id),
        user,
        edit_only=True,
    )
    try:
        return (await db.execute(query)).scalar_one()
    except NoResultFound as e:
        raise MemoryGroupNotFoundException from e


def _glossary_term_schema(term: GlossaryTerm, translation: TermTranslation | None) -> GlossaryTermSchema:
    return GlossaryTermSchema(
        term_id=term.term_id,
        term=term.term,
        term_kind=term.term_kind,
        review_status=term.review_status,
        translation=TermTranslationRead.model_validate(translation) if translation is not None else None,
    )


async def _enrich_memories(db: AsyncSession, memories: list[Memory], count: int) -> GlossaryMemoryPage:
    memory_ids = [memory.memory_id for memory in memories]
    terms_by_memory: dict[UUID, list[GlossaryTermSchema]] = {memory_id: [] for memory_id in memory_ids}
    if memory_ids:
        rows = (
            await db.execute(
                select(GlossaryAssociation.memory_id, GlossaryTerm, TermTranslation)
                .join(GlossaryTerm, GlossaryTerm.term_id == GlossaryAssociation.term_id)
                .outerjoin(TermTranslation, TermTranslation.term_id == GlossaryTerm.term_id)
                .where(GlossaryAssociation.memory_id.in_(memory_ids))
                .order_by(GlossaryAssociation.memory_id, GlossaryTerm.term, GlossaryTerm.term_id)
            )
        ).all()
        for memory_id, term, translation in rows:
            terms_by_memory[memory_id].append(_glossary_term_schema(term, translation))
    return GlossaryMemoryPage(
        count=count,
        rows=[
            GlossaryMemory(
                memory=MemorySchema.model_validate(memory),
                terms=terms_by_memory[memory.memory_id],
            )
            for memory in memories
        ],
    )


async def query_glossary_memories_at_chapter(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    chapter_id: UUID,
    skip: int = 0,
    limit: int = 100,
    *,
    created_exactly_at_chapter: bool = False,
    memory_types: list[MemoryType] | None = None,
) -> GlossaryMemoryPage:
    page = await memory_service.query_memories_at_chapter(
        db,
        user,
        memory_group_id,
        chapter_id,
        skip,
        limit,
        created_exactly_at_chapter=created_exactly_at_chapter,
        plugin_names=[GLOSSARY_PLUGIN_NAME],
        memory_types=memory_types,
    )
    return await _enrich_memories(db, page.rows, page.count)


async def query_glossary_memories(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    skip: int = 0,
    limit: int = 100,
    *,
    memory_types: list[MemoryType] | None = None,
) -> GlossaryMemoryPage:
    page = await memory_service.query_memories(
        db,
        user,
        memory_group_id,
        skip,
        limit,
        plugin_names=[GLOSSARY_PLUGIN_NAME],
        memory_types=memory_types,
    )
    return await _enrich_memories(db, page.rows, page.count)


async def query_glossary_terms(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    contains_query: ContainsQuery,
    skip: int = 0,
    limit: int = 100,
    *,
    chapter_id: UUID | None = None,
    search: str | None = None,
    review_statuses: list[ReviewStatus] | None = None,
) -> GlossaryTermPage:
    chapter_num: int | None = None
    chapter_content_id: UUID | None = None
    if chapter_id is not None:
        chapter_query = (
            select(Chapter.chapter_num)
            .join(MemoryGroup, MemoryGroup.novel_id == Chapter.novel_id)
            .where(Chapter.chapter_id == chapter_id, MemoryGroup.memory_group_id == memory_group_id)
        )
        chapter_query = memory_group_mod_access_select(chapter_query, user)
        try:
            chapter_num = (await db.execute(chapter_query)).scalar_one()
        except NoResultFound as e:
            raise ChapterNotFoundException from e
        chapter_content_id = await query_latest_chapter_content_id(db, user, chapter_id)

    def apply_filters[T: Select[*tuple[Any, ...]]](query: T) -> T:
        query = query.where(GlossaryTerm.memory_group_id == memory_group_id)
        query = glossary_term_mod_access_select(query, user)
        if chapter_content_id is not None:
            term_occurs_in_chapter = (
                select(1)
                .select_from(ChapterContent)
                .where(
                    ChapterContent.chapter_content_id == chapter_content_id,
                    contains_query(ChapterContent.chapter_content_text, GlossaryTerm.term),
                )
                .correlate(GlossaryTerm)
                .exists()
            )
            query = query.where(term_occurs_in_chapter)
        if search is not None:
            pattern = f"%{_escape_like(search)}%"
            translation_matches = (
                select(1)
                .select_from(TermTranslation)
                .where(
                    TermTranslation.term_id == GlossaryTerm.term_id,
                    TermTranslation.translation.ilike(pattern, escape="\\"),
                )
                .correlate(GlossaryTerm)
                .exists()
            )
            query = query.where(or_(GlossaryTerm.term.ilike(pattern, escape="\\"), translation_matches))
        if review_statuses is not None:
            query = query.where(GlossaryTerm.review_status.in_(review_statuses))
        return query

    count = (await db.execute(apply_filters(select(func.count(GlossaryTerm.term_id))))).scalar_one()

    memory_count = func.count(Memory.memory_id).label("associated_memory_count")
    memory_counts_query = (
        select(GlossaryAssociation.term_id.label("term_id"), memory_count)
        .join(Memory, Memory.memory_id == GlossaryAssociation.memory_id)
        .where(
            Memory.memory_group_id == memory_group_id,
            Memory.plugin_name == GLOSSARY_PLUGIN_NAME,
        )
        .group_by(GlossaryAssociation.term_id)
    )
    memory_counts_query = memory_mod_access_select(memory_counts_query, user)
    if chapter_num is not None:
        memory_counts_query = memory_counts_query.where(
            Memory.memory_start_num <= chapter_num,
            or_(Memory.memory_end_num.is_(None), Memory.memory_end_num > chapter_num),
        )
    memory_counts = memory_counts_query.subquery()
    associated_memory_count = func.coalesce(memory_counts.c.associated_memory_count, 0).label("associated_memory_count")
    rows = (
        await db.execute(
            apply_filters(
                select(GlossaryTerm, TermTranslation, associated_memory_count)
                .outerjoin(TermTranslation, TermTranslation.term_id == GlossaryTerm.term_id)
                .outerjoin(memory_counts, memory_counts.c.term_id == GlossaryTerm.term_id)
            )
            .order_by(associated_memory_count.desc(), GlossaryTerm.term, GlossaryTerm.term_id)
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return GlossaryTermPage(
        count=count,
        rows=[
            GlossaryTermSummary(
                term_id=term.term_id,
                term=term.term,
                term_kind=term.term_kind,
                review_status=term.review_status,
                translation=TermTranslationRead.model_validate(translation) if translation is not None else None,
                associated_memory_count=associated_count,
            )
            for term, translation, associated_count in rows
        ],
    )


async def query_memories_for_term(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    term_id: UUID,
    skip: int = 0,
    limit: int = 100,
    *,
    chapter_id: UUID | None = None,
) -> GlossaryMemoryPage:
    chapter_num: int | None = None
    if chapter_id is not None:
        chapter_query = (
            select(Chapter.chapter_num)
            .join(MemoryGroup, MemoryGroup.novel_id == Chapter.novel_id)
            .where(Chapter.chapter_id == chapter_id, MemoryGroup.memory_group_id == memory_group_id)
        )
        chapter_query = memory_group_mod_access_select(chapter_query, user)
        try:
            chapter_num = (await db.execute(chapter_query)).scalar_one()
        except NoResultFound as e:
            raise ChapterNotFoundException from e
    term_query = glossary_term_mod_access_select(
        select(GlossaryTerm).where(
            GlossaryTerm.term_id == term_id,
            GlossaryTerm.memory_group_id == memory_group_id,
        ),
        user,
    )
    try:
        (await db.execute(term_query)).scalar_one()
    except NoResultFound as e:
        raise GlossaryTermNotFoundException from e

    def apply_filters(query):
        query = (
            query.select_from(Memory)
            .join(GlossaryAssociation, GlossaryAssociation.memory_id == Memory.memory_id)
            .where(
                GlossaryAssociation.term_id == term_id,
                Memory.memory_group_id == memory_group_id,
                Memory.plugin_name == GLOSSARY_PLUGIN_NAME,
            )
        )
        if chapter_num is not None:
            query = query.where(
                Memory.memory_start_num <= chapter_num,
                or_(Memory.memory_end_num.is_(None), Memory.memory_end_num > chapter_num),
            )
        return memory_mod_access_select(query, user)

    count = (await db.execute(apply_filters(select(func.count(Memory.memory_id))))).scalar_one()
    memories = list(
        (
            await db.scalars(
                apply_filters(select(Memory))
                .order_by(Memory.memory_start_num.desc(), Memory.memory_id)
                .offset(skip)
                .limit(limit)
            )
        ).all()
    )
    return await _enrich_memories(db, memories, count)


async def query_terms_for_memory(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    memory_id: UUID,
) -> list[GlossaryTermSchema]:
    memory_query = memory_mod_access_select(
        select(Memory).where(
            Memory.memory_id == memory_id,
            Memory.memory_group_id == memory_group_id,
            Memory.plugin_name == GLOSSARY_PLUGIN_NAME,
        ),
        user,
    )
    try:
        (await db.execute(memory_query)).scalar_one()
    except NoResultFound as e:
        raise MemoryNotFoundException from e
    rows = (
        await db.execute(
            select(GlossaryTerm, TermTranslation)
            .join(GlossaryAssociation, GlossaryAssociation.term_id == GlossaryTerm.term_id)
            .outerjoin(TermTranslation, TermTranslation.term_id == GlossaryTerm.term_id)
            .where(GlossaryAssociation.memory_id == memory_id)
            .order_by(GlossaryTerm.term, GlossaryTerm.term_id)
        )
    ).all()
    return [_glossary_term_schema(term, translation) for term, translation in rows]


async def create_glossary_memory(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    chapter_id: UUID,
    chapter_content_id: UUID | None,
    memory_type: MemoryType,
    memory_content: str,
    term_ids: list[UUID],
    scope: Scope | None = None,
    mark: str | None = None,
) -> GlossaryMemory:
    memory_group = await _query_editable_group(db, user, memory_group_id)
    unique_term_ids = list(dict.fromkeys(term_ids))
    term_rows = (
        await db.execute(
            select(GlossaryTerm, TermTranslation)
            .outerjoin(TermTranslation, TermTranslation.term_id == GlossaryTerm.term_id)
            .where(
                GlossaryTerm.memory_group_id == memory_group_id,
                GlossaryTerm.term_id.in_(unique_term_ids),
            )
            .order_by(GlossaryTerm.term, GlossaryTerm.term_id)
        )
    ).all()
    if not unique_term_ids or len(term_rows) != len(unique_term_ids):
        raise GlossaryTermNotFoundException
    if (
        await db.scalar(
            select(Chapter.chapter_id).where(
                Chapter.chapter_id == chapter_id, Chapter.novel_id == memory_group.novel_id
            )
        )
        is None
    ):
        raise ChapterNotFoundException
    if chapter_content_id is None:
        chapter_content_id = await query_latest_chapter_content_id(db, user, chapter_id)
    context = MemAccessContext(
        memory_group_id=memory_group_id,
        chapter_id=chapter_id,
        chapter_content_id=chapter_content_id,
    )
    try:
        memory, _ = await access.create_memory(
            db,
            context,
            Creator.USER,
            memory_type,
            [term.term for term, _ in term_rows],
            memory_content,
            scope,
            mark,
        )
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return GlossaryMemory(
        memory=MemorySchema.model_validate(memory),
        terms=[_glossary_term_schema(term, translation) for term, translation in term_rows],
    )


async def create_glossary_term(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    term: str,
    term_kind: TermKind | None = None,
) -> GlossaryTermSchema:
    await _query_editable_group(db, user, memory_group_id)
    try:
        glossary_term = await access.create_term(db, memory_group_id, term, term_kind)
        await db.commit()
        return _glossary_term_schema(glossary_term, None)
    except IntegrityError as e:
        await db.rollback()
        raise GlossaryTermAlreadyExistsException from e
    except Exception:
        await db.rollback()
        raise


async def update_glossary_term(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    term_id: UUID,
    term: str,
    term_kind: TermKind | None,
) -> GlossaryTermSchema:
    query = (
        update(GlossaryTerm)
        .where(GlossaryTerm.term_id == term_id, GlossaryTerm.memory_group_id == memory_group_id)
        .values(term=term, term_kind=term_kind)
        .returning(GlossaryTerm)
    )
    query = glossary_term_mod_access_update(query, user)
    try:
        glossary_term = (await db.execute(query)).scalar_one()
        translation = await db.scalar(select(TermTranslation).where(TermTranslation.term_id == glossary_term.term_id))
        await db.commit()
        return _glossary_term_schema(glossary_term, translation)
    except NoResultFound as e:
        await db.rollback()
        raise GlossaryTermNotFoundException from e
    except IntegrityError as e:
        await db.rollback()
        raise GlossaryTermAlreadyExistsException from e
    except Exception:
        await db.rollback()
        raise


async def change_glossary_term_review_status(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    term_id: UUID,
    review_status: ReviewStatus,
) -> GlossaryTermSchema:
    query = (
        update(GlossaryTerm)
        .where(GlossaryTerm.term_id == term_id, GlossaryTerm.memory_group_id == memory_group_id)
        .values(review_status=review_status)
        .returning(GlossaryTerm)
    )
    query = glossary_term_mod_access_update(query, user)
    try:
        glossary_term = (await db.execute(query)).scalar_one()
        translation = await db.scalar(select(TermTranslation).where(TermTranslation.term_id == glossary_term.term_id))
        await db.commit()
        return _glossary_term_schema(glossary_term, translation)
    except NoResultFound as e:
        await db.rollback()
        raise GlossaryTermNotFoundException from e
    except Exception:
        await db.rollback()
        raise


async def replace_memory_terms(
    db: AsyncSession,
    user: User,
    memory_group_id: UUID,
    memory_id: UUID,
    term_ids: list[UUID],
) -> list[GlossaryTermSchema]:
    memory_query = memory_mod_access_select(
        select(Memory).where(
            Memory.memory_id == memory_id,
            Memory.memory_group_id == memory_group_id,
            Memory.plugin_name == GLOSSARY_PLUGIN_NAME,
        ),
        user,
        edit_only=True,
    )
    try:
        (await db.execute(memory_query)).scalar_one()
    except NoResultFound as e:
        raise MemoryNotFoundException from e

    unique_term_ids = list(dict.fromkeys(term_ids))
    term_rows = (
        await db.execute(
            glossary_term_mod_access_select(
                select(GlossaryTerm, TermTranslation)
                .outerjoin(TermTranslation, TermTranslation.term_id == GlossaryTerm.term_id)
                .where(
                    GlossaryTerm.memory_group_id == memory_group_id,
                    GlossaryTerm.term_id.in_(unique_term_ids),
                ),
                user,
                edit_only=True,
            ).order_by(GlossaryTerm.term, GlossaryTerm.term_id)
        )
    ).all()
    if len(term_rows) != len(unique_term_ids):
        raise GlossaryTermNotFoundException
    try:
        await db.execute(delete(GlossaryAssociation).where(GlossaryAssociation.memory_id == memory_id))
        db.add_all([GlossaryAssociation(memory_id=memory_id, term_id=term.term_id) for term, _ in term_rows])
        await db.commit()
        return [_glossary_term_schema(term, translation) for term, translation in term_rows]
    except Exception:
        await db.rollback()
        raise


async def delete_glossary_term(db: AsyncSession, user: User, memory_group_id: UUID, term_id: UUID) -> UUID:
    query = (
        delete(GlossaryTerm)
        .where(GlossaryTerm.term_id == term_id, GlossaryTerm.memory_group_id == memory_group_id)
        .returning(GlossaryTerm.term_id)
    )
    query = glossary_term_mod_access_delete(query, user)
    try:
        deleted_term_id = (await db.execute(query)).scalar_one()
        await db.commit()
        return deleted_term_id
    except NoResultFound as e:
        await db.rollback()
        raise GlossaryTermNotFoundException from e
    except Exception:
        await db.rollback()
        raise
