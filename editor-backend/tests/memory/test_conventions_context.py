from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.memory.access import MemAccessContext
from src.memory.agent.dependencies import MemAgentDeps
from src.memory.agent.toolsets.conventions import context as context_module
from src.memory.agent.toolsets.conventions.context import conventions_context
from src.memory.models import MemoryGroup
from src.memory.plugins.conventions.access import create_convention
from src.memory.plugins.conventions.types import ConventionCategory
from src.memory.plugins.glossary import access
from src.memory.plugins.glossary.models import GlossaryTerm
from src.memory.plugins.glossary.types import TermKind
from src.memory.plugins.translations.models import TermTranslation
from src.memory.types import Creator, MemoryType, ReviewStatus
from tests.fixtures.memory import seed_memory_novel

# Chapter 2's latest version drops 旧名; chapter 4 is after the anchor (chapter 3).
CHAPTER_TEXTS = {
    1: ["白玫走进来。"],
    2: ["旧名出现了。", "种级很重要。"],
    3: ["白玫谈到种级与方亭市。弃名也在。"],
    4: ["樱出现了。"],
}


async def _setup(db: AsyncSession) -> tuple[MemoryGroup, dict[int, MemAccessContext]]:
    _, group, contexts = await seed_memory_novel(db, CHAPTER_TEXTS, name="Context")
    for term, kind in [
        ("白玫", TermKind.PERSON),
        ("种级", TermKind.TITLE),
        ("方亭市", TermKind.PLACE),
        ("旧名", TermKind.PERSON),
        ("樱", TermKind.PERSON),
        ("弃名", TermKind.PERSON),
    ]:
        created = await access.create_term(db, group.memory_group_id, term, kind)
        if term == "弃名":
            created.review_status = ReviewStatus.REJECTED
    await db.commit()
    return group, contexts


async def test_context_lists_range_terms_with_current_definitions_translations_and_conventions(
    async_test_db: AsyncSession,
) -> None:
    group, contexts = await _setup(async_test_db)
    await access.create_memory(
        async_test_db, contexts[1], Creator.AGENT, MemoryType.DEFINITION, ["白玫"], "Old definition."
    )
    await access.create_memory(
        async_test_db, contexts[3], Creator.AGENT, MemoryType.DEFINITION, ["白玫"], "Current definition."
    )
    rejected, _ = await access.create_memory(
        async_test_db, contexts[3], Creator.AGENT, MemoryType.DEFINITION, ["方亭市"], "Rejected definition."
    )
    rejected.memory_review_status = ReviewStatus.REJECTED
    await access.create_memory(async_test_db, contexts[3], Creator.AGENT, MemoryType.DEFINITION, ["种级"], "长" * 300)
    terms = {term.term: term for term in await async_test_db.scalars(select(GlossaryTerm))}
    async_test_db.add(
        TermTranslation(term_id=terms["白玫"].term_id, translation="White Rose", creator_type=Creator.USER)
    )
    agent_draft = await create_convention(
        async_test_db,
        group.memory_group_id,
        category=ConventionCategory.NAMING,
        title="Ranks",
        rule="Use -rank.",
        rationale=None,
        creator_type=Creator.AGENT,
    )
    rejected_rule = await create_convention(
        async_test_db,
        group.memory_group_id,
        category=ConventionCategory.NAMING,
        title="Pinyin",
        rule="Use pinyin.",
        rationale="Readers asked.",
        creator_type=Creator.USER,
    )
    rejected_rule.review_status = ReviewStatus.REJECTED
    await create_convention(
        async_test_db,
        group.memory_group_id,
        category=ConventionCategory.STYLE,
        title="Tone",
        rule="Keep it light.",
        rationale=None,
        creator_type=Creator.USER,
    )
    await async_test_db.commit()
    deps = MemAgentDeps(db=async_test_db, mem_access_context=contexts[3])

    context = await conventions_context(deps, 2)

    assert not context.terms_truncated
    # Grouped by kind; 旧名 is only in an old version, 樱 is after the anchor, 弃名 is rejected.
    assert [(term.term, term.kind, term.first_chapter_num) for term in context.terms] == [
        ("白玫", TermKind.PERSON, 3),
        ("方亭市", TermKind.PLACE, 3),
        ("种级", TermKind.TITLE, 2),
    ]
    by_term = {term.term: term for term in context.terms}
    assert (by_term["白玫"].definition, by_term["白玫"].translation) == ("Current definition.", "White Rose")
    assert by_term["方亭市"].definition is None
    definition = by_term["种级"].definition
    assert definition is not None and len(definition) == 200 and definition.endswith("…")
    # Every category, rejected ones included, with handles registered for the run.
    shown = {convention.title: convention for convention in context.conventions}
    assert set(shown) == {"Ranks", "Pinyin", "Tone"}
    assert shown["Tone"].category == ConventionCategory.STYLE
    assert shown["Ranks"].editable and not shown["Pinyin"].editable
    assert shown["Pinyin"].review_status == ReviewStatus.REJECTED
    assert deps.convention_handles.get_uuid(shown["Ranks"].handle) == agent_draft.convention_id


async def test_range_terms_are_ordered_by_first_occurrence_and_capped(async_test_db: AsyncSession, monkeypatch) -> None:
    _, contexts = await _setup(async_test_db)

    rows, truncated = await access.get_terms_in_chapter_range(async_test_db, contexts[3], 2, limit=2)

    # First occurrences in chapters 2-3: 种级 (2), then 方亭市 and 白玫 (3).
    assert [(row.term.term, row.first_chapter_num) for row in rows] == [("种级", 2), ("方亭市", 3)]
    assert truncated

    monkeypatch.setattr(context_module, "MAX_CONTEXT_TERMS", 2)
    context = await conventions_context(MemAgentDeps(db=async_test_db, mem_access_context=contexts[3]), 2)
    assert [term.term for term in context.terms] == ["方亭市", "种级"] and context.terms_truncated


async def test_context_shows_alias_relations_for_listed_terms(async_test_db: AsyncSession) -> None:
    _, contexts = await _setup(async_test_db)
    await access.create_memory(
        async_test_db,
        contexts[3],
        Creator.AGENT,
        MemoryType.RELATION,
        ["白玫", "方亭市"],
        "白玫 is the codename used in 方亭市.",
        mark=access.ALIAS_PERSONA_MARK,
    )
    await access.create_memory(
        async_test_db, contexts[3], Creator.AGENT, MemoryType.RELATION, ["白玫", "种级"], "Not an alias.", mark="rank"
    )
    await async_test_db.commit()

    context = await conventions_context(MemAgentDeps(db=async_test_db, mem_access_context=contexts[3]), 2)

    by_term = {term.term: term.aliases for term in context.terms}
    assert by_term == {
        "白玫": ["白玫 is the codename used in 方亭市."],
        "方亭市": ["白玫 is the codename used in 方亭市."],
        "种级": [],
    }


async def test_get_terms_in_chapter_range_avoids_cartesian_sql_strpos_and_handles_short_and_tied_terms(
    async_test_db: AsyncSession,
) -> None:
    filler = "这是一段用于测试章节检索性能的普通正文内容。" * 60
    chapter_texts: dict[int, list[str]] = {chapter_num: [filler] for chapter_num in range(1, 31)}
    chapter_texts[1] = [f"{filler} 乙词 甲词"]
    chapter_texts[2] = [f"{filler} 旧版词", f"{filler} 单"]
    chapter_texts[3] = [f"{filler} 丙词"]
    chapter_texts[25] = [f"{filler} 晚词"]

    _, group, contexts = await seed_memory_novel(async_test_db, chapter_texts, name="RangePerf")
    for term in ["甲词", "乙词", "单", "旧版词", "丙词", "晚词", *(f"未出现词{i}" for i in range(100))]:
        await access.create_term(async_test_db, group.memory_group_id, term, TermKind.PERSON)
    await async_test_db.commit()

    executed_sql: list[str] = []
    engine = async_test_db.bind
    assert engine is not None
    sync_engine = engine.sync_engine

    def _record_sql(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        executed_sql.append(statement)

    event.listen(sync_engine, "before_cursor_execute", _record_sql)
    try:
        capped, truncated = await access.get_terms_in_chapter_range(async_test_db, contexts[30], None, limit=3)
        full, full_truncated = await access.get_terms_in_chapter_range(async_test_db, contexts[30], None, limit=20)
    finally:
        event.remove(sync_engine, "before_cursor_execute", _record_sql)

    assert not any("strpos(" in sql.lower() for sql in executed_sql)
    assert [(row.term.term, row.first_chapter_num) for row in capped] == [
        ("乙词", 1),
        ("甲词", 1),
        ("单", 2),
    ]
    assert truncated is True
    assert [(row.term.term, row.first_chapter_num) for row in full] == [
        ("乙词", 1),
        ("甲词", 1),
        ("单", 2),
        ("丙词", 3),
        ("晚词", 25),
    ]
    assert full_truncated is False
