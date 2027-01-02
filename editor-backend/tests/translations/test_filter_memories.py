from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.files.models import StoredFile
from src.memory.models import Memory, MemoryGroup
from src.memory.plugins.glossary.models import GlossaryAssociation, GlossaryTerm
from src.memory.schemas import Memory as MemorySchema
from src.memory.types import Creator, MemoryType, PluginName, ReviewStatus
from src.novels.models import Chapter, ChapterContent
from src.translations.actions.common.files import fetch_stored_file
from src.translations.actions.configs import FilterMemoriesConfig, MemoryFilterCategory
from src.translations.actions.filter_memories import classify_memory_category, filter_chapter_memories
from src.translations.jsonl import aiter_translation_records
from src.translations.models import TranslationStage, TranslationTask
from src.translations.records import ChapterRecord, MemoriesRecord
from src.translations.schemas import TranslationJobCreate
from src.translations.task_names import FILTER_MEMORIES_FILTER, LOAD_INPUTS_LOAD, TRANSLATE_PREPARE
from src.translations.tasks.jobs import create_job
from src.translations.types import TranslationTaskStatus as State
from test_support.steps import run_step, step_task
from test_support.test_data.scenarios import DatabaseScenario
from tests.files.test_access import MemoryObjectStore

load_inputs_step = run_step(LOAD_INPUTS_LOAD)
filter_memories_step = run_step(FILTER_MEMORIES_FILTER)


def _memory(
    *,
    memory_type: MemoryType = MemoryType.FACT,
    mark: str | None = None,
    content: str = "fact",
    start_num: int = 1,
    review_status: ReviewStatus = ReviewStatus.PENDING,
    plugin_name: PluginName = "glossary",
) -> MemorySchema:
    return MemorySchema(
        memory_id=uuid4(),
        memory_type=memory_type,
        mark=mark,
        memory_content=content,
        memory_start_num=start_num,
        memory_review_status=review_status,
        memory_end_num=None,
        supersedes_memory_id=None,
        creator_type=Creator.AGENT,
        plugin_name=plugin_name,
    )


def test_classify_memory_category_maps_known_marks_and_defaults() -> None:
    assert classify_memory_category(_memory(mark="gender")) == MemoryFilterCategory.GENDER
    assert classify_memory_category(_memory(mark="gender.presentation")) == MemoryFilterCategory.GENDER
    assert classify_memory_category(_memory(mark="gender.event.transformation")) == MemoryFilterCategory.GENDER
    assert classify_memory_category(_memory(mark="alias")) == MemoryFilterCategory.ALIASES
    assert classify_memory_category(_memory(mark="alias.persona")) == MemoryFilterCategory.ALIASES
    assert classify_memory_category(_memory(mark="impersonation")) == MemoryFilterCategory.ALIASES
    assert classify_memory_category(_memory(memory_type=MemoryType.RELATION, mark="kinship")) == (
        MemoryFilterCategory.RELATIONS
    )
    assert classify_memory_category(_memory(memory_type=MemoryType.DEFINITION, mark=None)) == (
        MemoryFilterCategory.DEFINITIONS
    )
    assert classify_memory_category(_memory(mark="cultivation_level")) == MemoryFilterCategory.CULTIVATION
    assert classify_memory_category(_memory(mark="appearance")) == MemoryFilterCategory.APPEARANCE
    assert classify_memory_category(_memory(mark="appearance.hair")) == MemoryFilterCategory.APPEARANCE
    assert classify_memory_category(_memory(mark="ability")) == MemoryFilterCategory.CHARACTER_FACTS
    assert classify_memory_category(_memory(mark=None)) == MemoryFilterCategory.UNMARKED
    assert classify_memory_category(_memory(mark="custom_future_mark")) == MemoryFilterCategory.UNMARKED


def test_filter_chapter_memories_caps_summaries_by_recency_after_review_filter() -> None:
    old_approved = _memory(
        memory_type=MemoryType.SUMMARY,
        content="ch 1 summary",
        start_num=1,
        review_status=ReviewStatus.APPROVED,
        plugin_name="continuity",
    )
    mid_approved = _memory(
        memory_type=MemoryType.SUMMARY,
        content="ch 2 summary",
        start_num=2,
        review_status=ReviewStatus.APPROVED,
        plugin_name="continuity",
    )
    latest_pending = _memory(
        memory_type=MemoryType.SUMMARY,
        content="ch 3 summary",
        start_num=3,
        review_status=ReviewStatus.PENDING,
        plugin_name="continuity",
    )
    # Intentionally unsorted input to verify recency selection is independent of input order.
    candidates = [old_approved, latest_pending, mid_approved]

    default_kept = filter_chapter_memories(
        candidates, chapter_text="", chapter_num=4, config=FilterMemoriesConfig(only_mentioned_terms=False)
    )
    assert [m.memory_id for m in default_kept] == [latest_pending.memory_id]

    approved_only = filter_chapter_memories(
        candidates,
        chapter_text="",
        chapter_num=4,
        config=FilterMemoriesConfig(
            max_summaries=1, review_statuses=[ReviewStatus.APPROVED], only_mentioned_terms=False
        ),
    )
    assert [m.memory_id for m in approved_only] == [mid_approved.memory_id]

    no_summaries = filter_chapter_memories(
        candidates,
        chapter_text="",
        chapter_num=4,
        config=FilterMemoriesConfig(max_summaries=0, only_mentioned_terms=False),
    )
    assert no_summaries == []

    all_summaries = filter_chapter_memories(
        candidates,
        chapter_text="",
        chapter_num=4,
        config=FilterMemoriesConfig(max_summaries=None, only_mentioned_terms=False),
    )
    assert [m.memory_id for m in all_summaries] == [m.memory_id for m in candidates]


def test_filter_chapter_memories_filters_categories_terms_aliases_and_event_lookback() -> None:
    primary_id, alias_id, second_hop_id, unmentioned_id = uuid4(), uuid4(), uuid4(), uuid4()
    term_names = {
        primary_id: "『林凡』",
        alias_id: "青云剑客",
        second_hop_id: "老祖",
        unmentioned_id: "路人甲",
    }

    primary_gender = _memory(mark="gender", content="Lin Fan is male")
    primary_appearance = _memory(mark="appearance.hair", content="Black hair")
    alias_link = _memory(memory_type=MemoryType.RELATION, mark="alias.persona", content="Alias link")
    second_hop_alias = _memory(memory_type=MemoryType.RELATION, mark="alias.persona", content="Second hop")
    second_hop_gender = _memory(mark="gender", content="Should not be pulled across 2 hops")
    unmentioned_gender = _memory(mark="gender", content="Unmentioned person")
    old_event = _memory(
        memory_type=MemoryType.EVENT, mark=None, content="Old battle", start_num=1, plugin_name="continuity"
    )
    recent_event = _memory(
        memory_type=MemoryType.EVENT, mark=None, content="Recent battle", start_num=8, plugin_name="continuity"
    )

    term_links: dict[UUID, frozenset[UUID]] = {
        primary_gender.memory_id: frozenset({primary_id}),
        primary_appearance.memory_id: frozenset({primary_id}),
        alias_link.memory_id: frozenset({primary_id, alias_id}),
        second_hop_alias.memory_id: frozenset({primary_id, second_hop_id}),
        second_hop_gender.memory_id: frozenset({second_hop_id}),
        unmentioned_gender.memory_id: frozenset({unmentioned_id}),
    }
    candidates = [
        primary_gender,
        primary_appearance,
        alias_link,
        second_hop_alias,
        second_hop_gender,
        unmentioned_gender,
        old_event,
        recent_event,
    ]

    # Chapter mentions only the alias "青云剑客": 1-hop expansion pulls primary's gender
    # and alias link, skips appearance (excluded by default categories), skips 2-hop gender,
    # skips unmentioned term, and applies default event lookback (3 chapters).
    kept = filter_chapter_memories(
        candidates,
        chapter_text="青云剑客拔剑而出。",
        chapter_num=10,
        config=FilterMemoriesConfig(),
        term_names_by_id=term_names,
        term_ids_by_memory_id=term_links,
    )
    assert [m.memory_id for m in kept] == [
        primary_gender.memory_id,
        alias_link.memory_id,
        second_hop_alias.memory_id,
        recent_event.memory_id,
    ]

    # With expand_aliases=False and event_lookback_chapters=None, primary_gender is dropped
    # while both old and recent events are kept.
    no_expand = filter_chapter_memories(
        candidates,
        chapter_text="青云剑客拔剑而出。",
        chapter_num=10,
        config=FilterMemoriesConfig(expand_aliases=False, event_lookback_chapters=None),
        term_names_by_id=term_names,
        term_ids_by_memory_id=term_links,
    )
    assert [m.memory_id for m in no_expand] == [alias_link.memory_id, old_event.memory_id, recent_event.memory_id]

    # Stripping enclosing marks matches "林凡" in chapter text against "『林凡』".
    stripped_match = filter_chapter_memories(
        [primary_gender, unmentioned_gender],
        chapter_text="林凡走进大殿。",
        chapter_num=10,
        config=FilterMemoriesConfig(expand_aliases=False),
        term_names_by_id=term_names,
        term_ids_by_memory_id=term_links,
    )
    assert [m.memory_id for m in stripped_match] == [primary_gender.memory_id]


def test_filter_chapter_memories_drops_unlinked_glossary_and_enforces_relation_terms() -> None:
    alice_id, bob_id, charlie_id = uuid4(), uuid4(), uuid4()
    term_names = {alice_id: "Alice", bob_id: "Bob", charlie_id: "Charlie"}

    unlinked_glossary = _memory(mark="gender", content="Orphaned glossary fact")
    alice_bob_rel = _memory(memory_type=MemoryType.RELATION, mark="kinship", content="Alice and Bob are siblings")
    alice_charlie_rel = _memory(memory_type=MemoryType.RELATION, mark="rivalry", content="Alice rivals Charlie")
    alice_alias = _memory(memory_type=MemoryType.RELATION, mark="alias", content="Alice is also known as Charlie")
    alice_def = _memory(memory_type=MemoryType.DEFINITION, mark=None, content="Verbose definition of Alice")

    term_links: dict[UUID, frozenset[UUID]] = {
        alice_bob_rel.memory_id: frozenset({alice_id, bob_id}),
        alice_charlie_rel.memory_id: frozenset({alice_id, charlie_id}),
        alice_alias.memory_id: frozenset({alice_id, charlie_id}),
        alice_def.memory_id: frozenset({alice_id}),
    }
    candidates = [unlinked_glossary, alice_bob_rel, alice_charlie_rel, alice_alias, alice_def]

    kept_strict = filter_chapter_memories(
        candidates,
        chapter_text="Alice met Bob at the gate.",
        chapter_num=5,
        config=FilterMemoriesConfig(expand_aliases=False),
        term_names_by_id=term_names,
        term_ids_by_memory_id=term_links,
    )
    assert [m.memory_id for m in kept_strict] == [alice_bob_rel.memory_id, alice_alias.memory_id]

    kept_any = filter_chapter_memories(
        candidates,
        chapter_text="Alice met Bob at the gate.",
        chapter_num=5,
        config=FilterMemoriesConfig(expand_aliases=False, require_all_relation_terms=False),
        term_names_by_id=term_names,
        term_ids_by_memory_id=term_links,
    )
    assert [m.memory_id for m in kept_any] == [
        alice_bob_rel.memory_id,
        alice_charlie_rel.memory_id,
        alice_alias.memory_id,
    ]


async def test_filter_memories_stage_reads_db_associations_caps_summaries_and_preserves_streams(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    novel = sample_scenario.novels["novel_1"]
    group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Filter stage", memory_language=novel.language_code)
    async_test_db.add(group)
    await async_test_db.flush()

    ch3 = Chapter(novel_id=novel.novel_id, chapter_num=3, chapter_title="Chapter 3")
    async_test_db.add(ch3)
    await async_test_db.flush()
    ch3_content = ChapterContent(
        chapter_id=ch3.chapter_id,
        chapter_content_text="青云剑客登上山巅。",
        chapter_content_version=1,
    )
    async_test_db.add(ch3_content)
    await async_test_db.flush()

    hero = GlossaryTerm(memory_group_id=group.memory_group_id, term="林凡")
    hero_alias = GlossaryTerm(memory_group_id=group.memory_group_id, term="青云剑客")
    other = GlossaryTerm(memory_group_id=group.memory_group_id, term="无关人物")
    rejected_term = GlossaryTerm(
        memory_group_id=group.memory_group_id,
        term="山巅",
        review_status=ReviewStatus.REJECTED,
    )
    async_test_db.add_all([hero, hero_alias, other, rejected_term])
    await async_test_db.flush()

    summary_ch1 = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.SUMMARY,
        memory_content="Summary of ch1",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="continuity",
    )
    summary_ch2 = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.SUMMARY,
        memory_content="Summary of ch2",
        memory_start_num=2,
        creator_type=Creator.AGENT,
        plugin_name="continuity",
    )
    hero_gender = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.FACT,
        mark="gender",
        memory_content="林凡 is male.",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    hero_appearance = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.FACT,
        mark="appearance.eyes",
        memory_content="林凡 has dark eyes.",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    alias_mem = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.RELATION,
        mark="alias.persona",
        memory_content="青云剑客 is an alias of 林凡.",
        memory_start_num=2,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    other_gender = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.FACT,
        mark="gender",
        memory_content="无关人物 is female.",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    rejected_term_mem = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.FACT,
        mark="gender",
        memory_content="Linked only to a rejected term.",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    async_test_db.add_all(
        [summary_ch1, summary_ch2, hero_gender, hero_appearance, alias_mem, other_gender, rejected_term_mem]
    )
    await async_test_db.flush()

    async_test_db.add_all(
        [
            GlossaryAssociation(term_id=hero.term_id, memory_id=hero_gender.memory_id),
            GlossaryAssociation(term_id=hero.term_id, memory_id=hero_appearance.memory_id),
            GlossaryAssociation(term_id=hero.term_id, memory_id=alias_mem.memory_id),
            GlossaryAssociation(term_id=hero_alias.term_id, memory_id=alias_mem.memory_id),
            GlossaryAssociation(term_id=other.term_id, memory_id=other_gender.memory_id),
            GlossaryAssociation(term_id=rejected_term.term_id, memory_id=rejected_term_mem.memory_id),
        ]
    )
    await async_test_db.flush()

    job_id = await create_job(
        async_test_db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": novel.novel_id,
                "config": {"batch_size": 10, "start_chapter_num": 3, "end_chapter_num": 4},
                "inputs": {"memories": {"type": "memories", "memory_group_id": str(group.memory_group_id)}},
                "stages": [
                    {"action": "filter_memories", "config": {}},
                    {"action": "translate", "config": {"model": "qwen-plus"}},
                ],
            }
        ),
    )
    tasks = list(
        await async_test_db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id)
            .order_by(TranslationStage.stage_num)
        )
    )
    load_task_id, filter_task_id, translate_task_id = (task.task_id for task in tasks)
    await async_test_db.commit()

    store = MemoryObjectStore()
    filter_dispatch, translate_dispatch = AsyncMock(), AsyncMock()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.load_inputs.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.filter_memories.get_async_object_store", lambda: store)
    monkeypatch.setattr(step_task(FILTER_MEMORIES_FILTER), "kiq", filter_dispatch)
    monkeypatch.setattr(step_task(TRANSLATE_PREPARE), "kiq", translate_dispatch)

    await load_inputs_step(load_task_id)
    filter_dispatch.assert_awaited_once_with(str(filter_task_id))

    await filter_memories_step(filter_task_id)
    translate_dispatch.assert_awaited_once_with(str(translate_task_id))

    async with testing_async_session_local() as db:
        filter_task = await db.get(TranslationTask, filter_task_id)
        assert filter_task is not None
        assert filter_task.status == State.COMPLETE
        assert filter_task.output_file_id is not None
        stored = await db.get(StoredFile, filter_task.output_file_id)
        assert stored is not None
        translate_task = await db.get(TranslationTask, translate_task_id)
        assert translate_task is not None
        assert translate_task.status == State.READY

    records = [record async for record in aiter_translation_records(fetch_stored_file(store, stored))]
    chapter_records = [record for record in records if isinstance(record, ChapterRecord)]
    memory_records = [record for record in records if isinstance(record, MemoriesRecord)]
    assert len(chapter_records) == 1
    assert chapter_records[0].chapter_id == ch3.chapter_id
    assert len(memory_records) == 1
    kept_ids = {memory.memory_id for memory in memory_records[0].payload}
    # Summary capped to ch2; hero gender pulled via 1-hop alias from 青云剑客;
    # hero appearance dropped by default categories; other_gender unmentioned;
    # rejected_term_mem dropped because its only linked term is REJECTED.
    assert kept_ids == {summary_ch2.memory_id, hero_gender.memory_id, alias_mem.memory_id}


async def test_filter_memories_stage_scopes_glossary_link_query_to_batch_candidates(
    async_test_db: AsyncSession,
    test_async_engine: AsyncEngine,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    novel = sample_scenario.novels["novel_1"]
    group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Scoped links", memory_language=novel.language_code)
    async_test_db.add(group)
    await async_test_db.flush()

    ch3 = Chapter(novel_id=novel.novel_id, chapter_num=3, chapter_title="Chapter 3")
    async_test_db.add(ch3)
    await async_test_db.flush()
    async_test_db.add(
        ChapterContent(chapter_id=ch3.chapter_id, chapter_content_text="林凡登场。", chapter_content_version=1)
    )
    term = GlossaryTerm(memory_group_id=group.memory_group_id, term="林凡")
    async_test_db.add(term)
    await async_test_db.flush()

    continuity_only = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.SUMMARY,
        memory_content="Prior summary",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="continuity",
    )
    future_glossary = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.FACT,
        mark="gender",
        memory_content="Future glossary fact outside batch",
        memory_start_num=50,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    async_test_db.add_all([continuity_only, future_glossary])
    await async_test_db.flush()
    async_test_db.add(GlossaryAssociation(term_id=term.term_id, memory_id=future_glossary.memory_id))
    await async_test_db.flush()

    job_id = await create_job(
        async_test_db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": novel.novel_id,
                "config": {"batch_size": 10, "start_chapter_num": 3, "end_chapter_num": 4},
                "inputs": {"memories": {"type": "memories", "memory_group_id": str(group.memory_group_id)}},
                "stages": [
                    {"action": "filter_memories", "config": {"only_mentioned_terms": True}},
                    {"action": "translate", "config": {"model": "qwen-plus"}},
                ],
            }
        ),
    )
    tasks = list(
        await async_test_db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id)
            .order_by(TranslationStage.stage_num)
        )
    )
    load_task_id, filter_task_id, _ = (task.task_id for task in tasks)
    await async_test_db.commit()

    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.load_inputs.get_async_object_store", lambda: store)
    monkeypatch.setattr("src.translations.actions.filter_memories.get_async_object_store", lambda: store)
    monkeypatch.setattr(step_task(FILTER_MEMORIES_FILTER), "kiq", AsyncMock())
    monkeypatch.setattr(step_task(TRANSLATE_PREPARE), "kiq", AsyncMock())

    await load_inputs_step(load_task_id)

    glossary_queries: list[str] = []

    def record_query(conn, cursor, statement, parameters, context, executemany):
        if "glossary_associations" in statement:
            glossary_queries.append(statement)

    event.listen(test_async_engine.sync_engine, "before_cursor_execute", record_query)
    try:
        await filter_memories_step(filter_task_id)
    finally:
        event.remove(test_async_engine.sync_engine, "before_cursor_execute", record_query)

    # No candidate glossary memories were loaded for chapter 3, so glossary_associations is never queried.
    assert glossary_queries == []
