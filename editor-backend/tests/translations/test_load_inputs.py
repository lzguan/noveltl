from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.files.models import StoredFile
from src.memory.models import Memory, MemoryGroup
from src.memory.plugins.conventions.models import TranslationConvention
from src.memory.plugins.conventions.types import ConventionCategory
from src.memory.plugins.glossary.models import GlossaryAssociation, GlossaryTerm
from src.memory.plugins.translations.models import TermTranslation
from src.memory.types import Creator, MemoryType, ReviewStatus
from src.novels.models import Chapter, ChapterContent
from src.translations.actions.actions import ActionTaskContext, TaskSnapshot
from src.translations.actions.common.files import _decompress_gzip, fetch_stored_file, store_lines
from src.translations.actions.common.inputs import iter_initial_records
from src.translations.actions.configs import LoadInputsConfig
from src.translations.jsonl import aiter_translation_records
from src.translations.models import TranslationJobChapter, TranslationStage, TranslationTask
from src.translations.records import ChapterRecord, ConventionsRecord, MemoriesRecord, TermsRecord, TranslationRecord
from src.translations.schemas import TranslationJobCreate
from src.translations.task_names import LOAD_INPUTS_LOAD
from src.translations.tasks.jobs import create_job
from src.translations.types import TranslationTaskStatus as State
from test_support.steps import run_step, step_task
from test_support.test_data.scenarios import DatabaseScenario
from tests.files.test_access import MemoryObjectStore


async def _group(db: AsyncSession, scenario: DatabaseScenario) -> MemoryGroup:
    novel = scenario.novels["novel_1"]
    group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Inputs", memory_language=novel.language_code)
    db.add(group)
    await db.flush()
    db.add(
        Memory(
            memory_group_id=group.memory_group_id,
            memory_observed_in=scenario.contents["chapter_1_v2"].chapter_content_id,
            memory_type=MemoryType.FACT,
            memory_content="Original candidate",
            memory_start_num=0,
            creator_type=Creator.USER,
            plugin_name="continuity",
        )
    )
    await db.flush()
    return group


def _request(scenario: DatabaseScenario, stage: dict, inputs: dict | None = None) -> TranslationJobCreate:
    return TranslationJobCreate.model_validate(
        {
            "novel_id": scenario.novels["novel_1"].novel_id,
            "config": {"batch_size": 100},
            "inputs": inputs or {},
            "stages": [stage],
        }
    )


async def _run_loader(
    db: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    request: TranslationJobCreate,
    next_step: str,
    before_load: Callable[[], Awaitable[None]] | None = None,
) -> tuple[list[TranslationRecord], list[UUID], TranslationTask, AsyncMock]:
    job_id = await create_job(db, request)
    rows = (
        await db.execute(
            select(TranslationTask, TranslationStage.action)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id)
            .order_by(TranslationStage.stage_num)
        )
    ).all()
    (loader, loader_action), (following, _) = rows
    assert loader_action == "load_inputs"
    assert (loader.status, following.status) == (State.READY, State.WAITING)
    chapter_ids = list(
        await db.scalars(select(TranslationJobChapter.chapter_id).where(TranslationJobChapter.job_id == job_id))
    )
    store, dispatch = MemoryObjectStore(), AsyncMock()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local", lambda: session_factory
    )
    monkeypatch.setattr("src.translations.actions.load_inputs.get_async_object_store", lambda: store)
    monkeypatch.setattr(step_task(next_step), "kiq", dispatch)

    if before_load is not None:
        await before_load()
    await run_step(LOAD_INPUTS_LOAD)(loader.task_id)

    await db.refresh(loader)
    await db.refresh(following)
    assert loader.status == State.COMPLETE and loader.output_file_id is not None
    stored = await db.get(StoredFile, loader.output_file_id)
    assert stored is not None
    records = [record async for record in aiter_translation_records(fetch_stored_file(store, stored))]
    return records, chapter_ids, following, dispatch


async def test_loader_captures_every_enabled_stream_and_readies_the_next_stage(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = await _group(async_test_db, sample_scenario)
    inputs = {
        "memories": {
            "type": "memories",
            "memory_group_id": str(group.memory_group_id),
            "exclude_current_chapter": False,
        }
    }
    request = _request(sample_scenario, {"action": "prune_memories", "config": {"model": "qwen-plus"}}, inputs)

    records, chapter_ids, following, dispatch = await _run_loader(
        async_test_db,
        testing_async_session_local,
        monkeypatch,
        request,
        "src.translations.actions.prune_memories.prepare",
    )

    assert {(record.chapter_id, record.stream, record.data_name) for record in records} == {
        (chapter_id, name, name) for chapter_id in chapter_ids for name in ("chapter", "memories")
    }
    assert any(
        isinstance(record, MemoriesRecord)
        and [item.memory_content for item in record.payload] == ["Original candidate"]
        for record in records
    )
    assert following.status == State.READY
    dispatch.assert_called_once_with(str(following.task_id))


async def test_loader_captures_only_chapters_when_no_streams_are_enabled(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request(sample_scenario, {"action": "translate", "config": {"model": "qwen-plus"}})

    records, chapter_ids, _, _ = await _run_loader(
        async_test_db, testing_async_session_local, monkeypatch, request, "src.translations.actions.translate.prepare"
    )

    assert all(isinstance(record, ChapterRecord) and record.payload for record in records)
    assert {record.chapter_id for record in records} == set(chapter_ids)


def test_creation_rejects_stages_whose_streams_the_job_does_not_load(sample_scenario: DatabaseScenario) -> None:
    with pytest.raises(ValidationError, match="stage 1 requires memories"):
        _request(sample_scenario, {"action": "prune_memories", "config": {"model": "qwen-plus"}})
    with pytest.raises(ValidationError, match="must be named 'memories'"):
        _request(
            sample_scenario,
            {"action": "translate", "config": {"model": "qwen-plus"}},
            {"side": {"type": "memories", "memory_group_id": "00000000-0000-0000-0000-000000000001"}},
        )


async def test_loader_rejects_a_memory_group_from_another_novel(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The service checks ownership at creation; the loader checks again in case the group moved since.
    group = await _group(async_test_db, sample_scenario)
    inputs = {
        stream: {"type": stream, "memory_group_id": str(group.memory_group_id)}
        for stream in ("memories", "terms", "conventions")
    }
    request = _request(sample_scenario, {"action": "translate", "config": {"model": "qwen-plus"}}, inputs)
    job_id = await create_job(async_test_db, request)
    group.novel_id = sample_scenario.novels["novel_2"].novel_id
    await async_test_db.commit()
    loader = (
        await async_test_db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id, TranslationStage.stage_num == 0)
        )
    ).one()
    store = MemoryObjectStore()
    monkeypatch.setattr(
        "src.translations.actions.execution.taskiq_actions.get_taskiq_session_local",
        lambda: testing_async_session_local,
    )
    monkeypatch.setattr("src.translations.actions.load_inputs.get_async_object_store", lambda: store)

    with pytest.raises(ValueError, match="does not belong"):
        await run_step(LOAD_INPUTS_LOAD)(loader.task_id)

    await async_test_db.refresh(loader)
    assert loader.output_file_id is None and loader.failed_at is not None
    assert not store.objects


async def test_loader_snapshots_usable_terms_for_pinned_text_and_global_conventions(
    async_test_db: AsyncSession,
    test_async_engine: AsyncEngine,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = await _group(async_test_db, sample_scenario)
    # Scenario rows belong to the sync session; edit them through the async one.
    source = await async_test_db.get_one(ChapterContent, sample_scenario.contents["chapter_1_v2"].chapter_content_id)
    source.chapter_content_text = "Alpha Approved RejectedTerm RejectedMapping Unmapped"
    chapter_id = source.chapter_id
    other_group = MemoryGroup(novel_id=group.novel_id, memory_group_name="Other", memory_language="en")
    second = Chapter(novel_id=group.novel_id, chapter_num=100, chapter_title="No matches")
    async_test_db.add_all([other_group, second])
    await async_test_db.flush()
    second_id = second.chapter_id
    async_test_db.add(
        ChapterContent(chapter_id=second_id, chapter_content_version=1, chapter_content_text="No matches")
    )
    for name, term_status, translation_status in [
        ("Alpha", ReviewStatus.PENDING, ReviewStatus.PENDING),
        ("Approved", ReviewStatus.APPROVED, ReviewStatus.APPROVED),
        ("RejectedTerm", ReviewStatus.REJECTED, ReviewStatus.PENDING),
        ("RejectedMapping", ReviewStatus.PENDING, ReviewStatus.REJECTED),
        ("Absent", ReviewStatus.PENDING, ReviewStatus.PENDING),
        ("NewOnly", ReviewStatus.PENDING, ReviewStatus.PENDING),
    ]:
        term = GlossaryTerm(memory_group_id=group.memory_group_id, term=name, review_status=term_status)
        async_test_db.add(term)
        await async_test_db.flush()
        async_test_db.add(
            TermTranslation(
                term_id=term.term_id,
                translation=f"English {name}",
                review_status=translation_status,
                creator_type=Creator.USER,
            )
        )
    async_test_db.add(GlossaryTerm(memory_group_id=group.memory_group_id, term="Unmapped"))
    foreign_term = GlossaryTerm(memory_group_id=other_group.memory_group_id, term="Alpha")
    async_test_db.add(foreign_term)
    await async_test_db.flush()
    async_test_db.add(
        TermTranslation(term_id=foreign_term.term_id, translation="Wrong group", creator_type=Creator.USER)
    )
    for title, category, status, owner in [
        ("Names", ConventionCategory.NAMING, ReviewStatus.PENDING, group),
        ("Voice", ConventionCategory.STYLE, ReviewStatus.APPROVED, group),
        ("Rejected", ConventionCategory.STYLE, ReviewStatus.REJECTED, group),
        ("Foreign", ConventionCategory.NAMING, ReviewStatus.APPROVED, other_group),
    ]:
        async_test_db.add(
            TranslationConvention(
                memory_group_id=owner.memory_group_id,
                category=category,
                title=title,
                rule=f"Rule for {title}",
                rationale=None,
                review_status=status,
                creator_type=Creator.USER,
            )
        )
    await async_test_db.flush()
    inputs = {
        stream: {"type": stream, "memory_group_id": str(group.memory_group_id)} for stream in ("terms", "conventions")
    }
    request = _request(sample_scenario, {"action": "translate", "config": {"model": "qwen-plus"}}, inputs)

    async def edit_after_pinning() -> None:
        async_test_db.add(
            ChapterContent(chapter_id=chapter_id, chapter_content_version=3, chapter_content_text="NewOnly")
        )
        await async_test_db.commit()

    chapter_reads: list[str] = []

    def record_query(conn, cursor, statement, parameters, context, executemany):
        if "chapter_content_text" in statement and "source_chapter_content_id" in statement:
            chapter_reads.append(statement)

    event.listen(test_async_engine.sync_engine, "before_cursor_execute", record_query)
    try:
        records, chapter_ids, following, _ = await _run_loader(
            async_test_db,
            testing_async_session_local,
            monkeypatch,
            request,
            "src.translations.actions.translate.prepare",
            edit_after_pinning,
        )
    finally:
        event.remove(test_async_engine.sync_engine, "before_cursor_execute", record_query)
    assert len(chapter_reads) == 1
    assert {(record.chapter_id, record.stream) for record in records} == {
        (chapter, stream) for chapter in chapter_ids for stream in ("chapter", "terms", "conventions")
    }
    terms = {record.chapter_id: record.payload for record in records if isinstance(record, TermsRecord)}
    assert terms[chapter_id] == {"Alpha": "English Alpha", "Approved": "English Approved"}
    assert terms[second_id] == {}
    conventions = [record for record in records if isinstance(record, ConventionsRecord)]
    assert len(conventions) == len(chapter_ids)
    for record in conventions:
        assert {(item.category, item.title, item.rule, item.rationale) for item in record.payload} == {
            (ConventionCategory.NAMING, "Names", "Rule for Names", None),
            (ConventionCategory.STYLE, "Voice", "Rule for Voice", None),
        }
    assert following.status == State.READY


async def test_loader_emits_empty_records_for_an_independently_enabled_stream(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = await _group(async_test_db, sample_scenario)
    request = _request(
        sample_scenario,
        {"action": "translate", "config": {"model": "qwen-plus"}},
        {"conventions": {"type": "conventions", "memory_group_id": str(group.memory_group_id)}},
    )
    records, chapter_ids, _, _ = await _run_loader(
        async_test_db, testing_async_session_local, monkeypatch, request, "src.translations.actions.translate.prepare"
    )
    assert {(record.chapter_id, record.stream) for record in records} == {
        (chapter, name) for chapter in chapter_ids for name in ("chapter", "conventions")
    }
    assert all(not record.payload for record in records if record.stream == "conventions")


async def test_iter_initial_records_releases_db_transaction_before_yielding(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
) -> None:
    group = await _group(async_test_db, sample_scenario)
    inputs = {
        stream: {"type": stream, "memory_group_id": str(group.memory_group_id)}
        for stream in ("memories", "terms", "conventions")
    }
    request = _request(sample_scenario, {"action": "translate", "config": {"model": "qwen-plus"}}, inputs)
    job_id = await create_job(async_test_db, request)
    stage, task = (
        await async_test_db.execute(
            select(TranslationStage, TranslationTask)
            .join(TranslationTask, TranslationTask.stage_id == TranslationStage.stage_id)
            .where(TranslationStage.job_id == job_id, TranslationStage.stage_num == 0)
        )
    ).one()

    seen_streams: set[str] = set()
    async with testing_async_session_local() as worker_db:
        context = ActionTaskContext(
            db=worker_db,
            task=TaskSnapshot(task.task_id, task.stage_id, task.batch_id, task.output_file_id),
        )
        config = LoadInputsConfig.model_validate(stage.config)
        async for record in iter_initial_records(context, stage, config.inputs):
            assert not worker_db.in_transaction(), f"DB transaction still open while yielding {record.stream}"
            seen_streams.add(record.stream)

    assert seen_streams == {"chapter", "memories", "terms", "conventions"}


async def test_store_lines_gzips_and_round_trips_through_fetch_stored_file(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
) -> None:
    from src.lib.aiter import as_async_iter

    request = _request(sample_scenario, {"action": "translate", "config": {"model": "qwen-plus"}})
    job_id = await create_job(async_test_db, request)
    task = (
        await async_test_db.scalars(
            select(TranslationTask)
            .join(TranslationStage, TranslationStage.stage_id == TranslationTask.stage_id)
            .where(TranslationStage.job_id == job_id, TranslationStage.stage_num == 0)
        )
    ).one()
    context = ActionTaskContext(
        db=async_test_db,
        task=TaskSnapshot(task.task_id, task.stage_id, task.batch_id, task.output_file_id),
    )
    store = MemoryObjectStore()
    payload_lines = [b'{"chapter":1,"text":"hello"}\n', b'{"chapter":2,"text":"world"}\n']

    file_id = await store_lines(context, store, as_async_iter(payload_lines))
    stored = await async_test_db.get(StoredFile, file_id)
    assert stored is not None
    assert stored.content_encoding == "gzip"
    assert store.objects[stored.object_key].startswith(b"\x1f\x8b")
    assert b"".join([chunk async for chunk in fetch_stored_file(store, stored)]) == b"".join(payload_lines)


async def test_decompress_gzip_handles_bounded_chunks_multi_member_and_errors() -> None:
    import gzip
    import hashlib
    from uuid import uuid4

    from src.lib.aiter import as_async_iter
    from test_support.aiter import alist

    payload_a = (b'{"chapter":1,"text":"' + b"repeat-" * 1000 + b'"}\n') * 3
    payload_b = b'{"chapter":2,"text":"second member"}\n'
    gz_a = gzip.compress(payload_a, mtime=0)
    gz_b = gzip.compress(payload_b, mtime=0)
    compressed = gz_a + gz_b

    # Small input and output chunks exercise unconsumed_tail draining and mid-chunk multi-member boundary.
    small_input = as_async_iter(compressed[i : i + 64] for i in range(0, len(compressed), 64))
    chunks = await alist(_decompress_gzip(small_input, max_chunk_size=64))
    assert b"".join(chunks) == payload_a + payload_b
    assert all(len(chunk) <= 64 for chunk in chunks)

    # Member-aligned chunks exercise member 2 starting on a fresh chunk after EOF.
    aligned_chunks = await alist(_decompress_gzip(as_async_iter([gz_a, gz_b]), max_chunk_size=64))
    assert b"".join(aligned_chunks) == payload_a + payload_b

    with pytest.raises(ValueError, match="Truncated gzip stream"):
        await alist(_decompress_gzip(as_async_iter([gz_a[:-6]]), max_chunk_size=16))

    store = MemoryObjectStore()
    unknown_file = StoredFile(
        file_id=uuid4(),
        storage_name="default",
        bucket="noveltl",
        object_key="translations/brotli",
        content_type="application/jsonl",
        content_encoding="br",
        byte_size=4,
        sha256=hashlib.sha256(b"data").hexdigest(),
    )
    store.objects[unknown_file.object_key] = b"data"
    with pytest.raises(ValueError, match="Unsupported content_encoding"):
        await alist(fetch_stored_file(store, unknown_file))


def test_select_chapter_terms_expands_active_aliases_transitively_and_bounds_traversal() -> None:
    from src.translations.actions.common.term_inputs import AliasPair, select_chapter_terms

    translations = {
        "『林凡』": "Lin Fan",
        "剑尊": "Sword Sovereign",
        "路人": "Passerby",
    }
    alias_pairs = [
        AliasPair("『林凡』", "青云剑客", start_num=1, end_num=None),
        AliasPair("青云剑客", "剑尊", start_num=3, end_num=10),
        AliasPair("『林凡』", "未来称号", start_num=12, end_num=None),
    ]

    # Mentioning untranslated alias "青云剑客" at chapter 5 pulls both "『林凡』" and "剑尊".
    assert select_chapter_terms(translations, alias_pairs, chapter_num=5, chapter_text="青云剑客现身。") == {
        "『林凡』": "Lin Fan",
        "剑尊": "Sword Sovereign",
    }
    # At chapter 2, the ch3..10 link is not active yet.
    assert select_chapter_terms(translations, alias_pairs, chapter_num=2, chapter_text="剑尊现身。") == {
        "剑尊": "Sword Sovereign",
    }
    # At chapter 10, the ch3..10 link has expired (exclusive end_num).
    assert select_chapter_terms(translations, alias_pairs, chapter_num=10, chapter_text="剑尊现身。") == {
        "剑尊": "Sword Sovereign",
    }
    # Future alias link at chapter 12 is inactive at chapter 11, active at chapter 12.
    assert select_chapter_terms(translations, alias_pairs, chapter_num=11, chapter_text="未来称号") == {}
    assert select_chapter_terms(translations, alias_pairs, chapter_num=12, chapter_text="未来称号") == {
        "『林凡』": "Lin Fan",
    }
    # Bounding caps deep chains deterministically.
    chain_pairs = [AliasPair(f"T{i}", f"T{i + 1}", start_num=1, end_num=None) for i in range(6)]
    chain_translations = {f"T{i}": f"Term {i}" for i in range(7)}
    bounded = select_chapter_terms(
        chain_translations,
        chain_pairs,
        chapter_num=1,
        chapter_text="T0",
        max_alias_terms=3,
        max_alias_edges=2,
    )
    assert bounded == {"T0": "Term 0", "T1": "Term 1", "T2": "Term 2"}


async def test_loader_expands_active_pairwise_alias_terms_into_terms_stream(
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    novel = sample_scenario.novels["novel_1"]
    group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Alias terms", memory_language=novel.language_code)
    async_test_db.add(group)
    await async_test_db.flush()

    ch5 = Chapter(novel_id=novel.novel_id, chapter_num=5, chapter_title="剑尊降临")
    async_test_db.add(ch5)
    await async_test_db.flush()
    async_test_db.add(
        ChapterContent(
            chapter_id=ch5.chapter_id,
            chapter_content_version=1,
            chapter_content_text="青云剑客与三人组和被拒别称同行。",
        )
    )

    canonical = GlossaryTerm(memory_group_id=group.memory_group_id, term="林凡")
    alias_mid = GlossaryTerm(memory_group_id=group.memory_group_id, term="青云剑客")
    alias_title = GlossaryTerm(memory_group_id=group.memory_group_id, term="剑尊")
    future_canonical = GlossaryTerm(memory_group_id=group.memory_group_id, term="未来人物")
    triad_a = GlossaryTerm(memory_group_id=group.memory_group_id, term="三人组")
    triad_b = GlossaryTerm(memory_group_id=group.memory_group_id, term="三人甲")
    triad_c = GlossaryTerm(memory_group_id=group.memory_group_id, term="三人乙")
    rejected_alias = GlossaryTerm(
        memory_group_id=group.memory_group_id, term="被拒别称", review_status=ReviewStatus.REJECTED
    )
    rejected_target = GlossaryTerm(memory_group_id=group.memory_group_id, term="被拒目标")
    async_test_db.add_all(
        [
            canonical,
            alias_mid,
            alias_title,
            future_canonical,
            triad_a,
            triad_b,
            triad_c,
            rejected_alias,
            rejected_target,
        ]
    )
    await async_test_db.flush()

    for term_row, english in [
        (canonical, "Lin Fan"),
        (future_canonical, "Future Person"),
        (triad_b, "Triad B"),
        (rejected_target, "Rejected Target"),
    ]:
        async_test_db.add(TermTranslation(term_id=term_row.term_id, translation=english, creator_type=Creator.USER))

    active_alias_1 = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.RELATION,
        mark="alias.persona",
        memory_content="青云剑客 is 林凡",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    active_alias_2 = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.RELATION,
        mark="alias",
        memory_content="剑尊 is 青云剑客",
        memory_start_num=5,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    future_alias = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.RELATION,
        mark="alias.persona",
        memory_content="青云剑客 is 未来人物",
        memory_start_num=6,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    triad_relation = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.RELATION,
        mark="alias",
        memory_content="Non-pairwise alias with 3 terms",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    rejected_term_alias = Memory(
        memory_group_id=group.memory_group_id,
        memory_type=MemoryType.RELATION,
        mark="alias",
        memory_content="Links rejected alias term",
        memory_start_num=1,
        creator_type=Creator.AGENT,
        plugin_name="glossary",
    )
    async_test_db.add_all([active_alias_1, active_alias_2, future_alias, triad_relation, rejected_term_alias])
    await async_test_db.flush()

    async_test_db.add_all(
        [
            GlossaryAssociation(term_id=canonical.term_id, memory_id=active_alias_1.memory_id),
            GlossaryAssociation(term_id=alias_mid.term_id, memory_id=active_alias_1.memory_id),
            GlossaryAssociation(term_id=alias_mid.term_id, memory_id=active_alias_2.memory_id),
            GlossaryAssociation(term_id=alias_title.term_id, memory_id=active_alias_2.memory_id),
            GlossaryAssociation(term_id=alias_mid.term_id, memory_id=future_alias.memory_id),
            GlossaryAssociation(term_id=future_canonical.term_id, memory_id=future_alias.memory_id),
            GlossaryAssociation(term_id=triad_a.term_id, memory_id=triad_relation.memory_id),
            GlossaryAssociation(term_id=triad_b.term_id, memory_id=triad_relation.memory_id),
            GlossaryAssociation(term_id=triad_c.term_id, memory_id=triad_relation.memory_id),
            GlossaryAssociation(term_id=rejected_alias.term_id, memory_id=rejected_term_alias.memory_id),
            GlossaryAssociation(term_id=rejected_target.term_id, memory_id=rejected_term_alias.memory_id),
        ]
    )
    await async_test_db.flush()

    request = TranslationJobCreate.model_validate(
        {
            "novel_id": novel.novel_id,
            "config": {"batch_size": 10, "start_chapter_num": 5, "end_chapter_num": 6},
            "inputs": {"terms": {"type": "terms", "memory_group_id": str(group.memory_group_id)}},
            "stages": [{"action": "translate", "config": {"model": "qwen-plus"}}],
        }
    )
    records, _, _, _ = await _run_loader(
        async_test_db,
        testing_async_session_local,
        monkeypatch,
        request,
        "src.translations.actions.translate.prepare",
    )
    terms_by_chapter = {record.chapter_id: record.payload for record in records if isinstance(record, TermsRecord)}
    assert terms_by_chapter[ch5.chapter_id] == {"林凡": "Lin Fan"}
