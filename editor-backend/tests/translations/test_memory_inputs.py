from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from src.memory.models import Memory, MemoryGroup
from src.memory.types import Creator, MemoryType, ReviewStatus
from src.novels.models import Chapter, ChapterContent
from src.translations.actions.common.memory_inputs import (
    MAX_LOADED_SUMMARIES_PER_CHAPTER,
    build_batch_memory_records,
    fetch_batch_memory_rows,
)
from src.translations.schemas import TranslationJobCreate
from src.translations.tasks.jobs import create_job
from test_support.test_data.scenarios import DatabaseScenario


async def test_batch_candidates_respect_boundaries_filters_and_use_one_query(
    test_db: Session,
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
) -> None:
    # Preparation needs stable chapter-local indices and all chapters, even when
    # no candidates match. SQL fetches distinct memories for the batch range in
    # one query without repeating rows per chapter.
    novel = sample_scenario.novels["novel_1"]
    chapter = sample_scenario.chapters["chapter_1"]
    chapter.chapter_num = 10
    second = Chapter(novel_id=novel.novel_id, chapter_num=11, chapter_title="Next")
    third = Chapter(novel_id=novel.novel_id, chapter_num=12, chapter_title="Third")
    test_db.add_all([second, third])
    test_db.flush()
    test_db.add_all(
        [
            ChapterContent(chapter_id=second.chapter_id, chapter_content_version=1, chapter_content_text="Next text"),
            ChapterContent(chapter_id=third.chapter_id, chapter_content_version=1, chapter_content_text="Third text"),
        ]
    )
    group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Candidates", memory_language=novel.language_code)
    foreign_group = MemoryGroup(
        novel_id=sample_scenario.novels["novel_2"].novel_id,
        memory_group_name="Other novel",
        memory_language=novel.language_code,
    )
    test_db.add_all([group, foreign_group])
    test_db.flush()
    candidates = [
        ("prior", 9, None, ReviewStatus.PENDING, "continuity", group),
        ("mid_batch_end", 8, 11, ReviewStatus.APPROVED, "continuity", group),
        ("same", 10, None, ReviewStatus.APPROVED, "glossary", group),
        ("expired", 8, 10, ReviewStatus.APPROVED, "continuity", group),
        ("future", 13, None, ReviewStatus.APPROVED, "continuity", group),
        ("rejected", 9, None, ReviewStatus.REJECTED, "continuity", group),
        ("foreign", 9, None, ReviewStatus.APPROVED, "continuity", foreign_group),
    ]
    for name, start, end, review, plugin, owner in candidates:
        test_db.add(
            Memory(
                memory_group_id=owner.memory_group_id,
                memory_observed_in=sample_scenario.contents["chapter_1_v2"].chapter_content_id,
                memory_type=MemoryType.FACT,
                memory_content=name,
                memory_start_num=start,
                memory_end_num=end,
                memory_review_status=review,
                creator_type=Creator.USER,
                plugin_name=plugin,
            )
        )
    test_db.commit()
    group_id = group.memory_group_id
    foreign_group_id = foreign_group.memory_group_id
    job_id = await create_job(
        async_test_db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": novel.novel_id,
                "config": {"batch_size": 10},
                "inputs": {"memories": {"type": "memories", "memory_group_id": group.memory_group_id}},
                "stages": [{"action": "prune_memories", "config": {"model": "qwen-plus"}}],
            }
        ),
    )
    chapters = [(chapter.chapter_id, 10), (second.chapter_id, 11), (third.chapter_id, 12)]
    chapter_ids = [chapter_id for chapter_id, _ in chapters]
    statements: list[str] = []

    def record_query(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    connection = (await async_test_db.connection()).sync_connection
    event.listen(connection, "before_cursor_execute", record_query)
    try:
        rows = await fetch_batch_memory_rows(
            async_test_db,
            job_id=job_id,
            min_chapter_num=10,
            max_chapter_num=12,
            memory_group_id=group_id,
        )
    finally:
        event.remove(connection, "before_cursor_execute", record_query)
    assert len(statements) == 1
    records = list(build_batch_memory_records(chapters, rows))
    assert [record.chapter_id for record in records] == chapter_ids
    assert [[m.memory_content for m in record.payload] for record in records] == [
        ["prior", "mid_batch_end"],
        ["same", "prior"],
        ["same", "prior"],
    ]

    included_rows = await fetch_batch_memory_rows(
        async_test_db,
        job_id=job_id,
        min_chapter_num=10,
        max_chapter_num=12,
        memory_group_id=group_id,
        exclude_current_chapter=False,
    )
    included = list(build_batch_memory_records(chapters, included_rows, exclude_current_chapter=False))
    assert [m.memory_content for m in included[0].payload] == ["same", "prior", "mid_batch_end"]

    filtered_rows = await fetch_batch_memory_rows(
        async_test_db,
        job_id=job_id,
        min_chapter_num=10,
        max_chapter_num=12,
        memory_group_id=group_id,
        plugin_names=["glossary"],
        memory_types=[MemoryType.FACT],
    )
    filtered = list(build_batch_memory_records(chapters, filtered_rows))
    assert [[m.memory_content for m in r.payload] for r in filtered] == [[], ["same"], ["same"]]

    empty_rows = await fetch_batch_memory_rows(
        async_test_db,
        job_id=job_id,
        min_chapter_num=10,
        max_chapter_num=12,
        memory_group_id=group_id,
        memory_types=[],
    )
    empty = list(build_batch_memory_records(chapters, empty_rows))
    assert len(empty) == 3 and all(not r.payload for r in empty)

    foreign_rows = await fetch_batch_memory_rows(
        async_test_db,
        job_id=job_id,
        min_chapter_num=10,
        max_chapter_num=12,
        memory_group_id=foreign_group_id,
    )
    foreign = list(build_batch_memory_records(chapters, foreign_rows))
    assert len(foreign) == 3 and all(not r.payload for r in foreign)


async def test_batch_memory_loader_caps_prior_and_per_chapter_summaries_without_capping_other_types(
    test_db: Session,
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
) -> None:
    novel = sample_scenario.novels["novel_1"]
    ch_start = sample_scenario.chapters["chapter_1"]
    ch_start.chapter_num = 20
    ch_mid = Chapter(novel_id=novel.novel_id, chapter_num=21, chapter_title="Ch 21")
    ch_end = Chapter(novel_id=novel.novel_id, chapter_num=22, chapter_title="Ch 22")
    test_db.add_all([ch_mid, ch_end])
    test_db.flush()
    test_db.add_all(
        [
            ChapterContent(chapter_id=ch_mid.chapter_id, chapter_content_version=1, chapter_content_text="Mid"),
            ChapterContent(chapter_id=ch_end.chapter_id, chapter_content_version=1, chapter_content_text="End"),
        ]
    )
    group = MemoryGroup(novel_id=novel.novel_id, memory_group_name="Summary cap", memory_language=novel.language_code)
    test_db.add(group)
    test_db.flush()

    # 15 historical summaries prior to ch 20 plus 2 in-batch summaries (ch 20, 21),
    # plus 12 non-summary facts prior to ch 20 (which must NOT be capped).
    for num in range(1, 16):
        test_db.add(
            Memory(
                memory_group_id=group.memory_group_id,
                memory_type=MemoryType.SUMMARY,
                memory_content=f"summary-{num}",
                memory_start_num=num,
                memory_review_status=ReviewStatus.APPROVED,
                creator_type=Creator.AGENT,
                plugin_name="continuity",
            )
        )
    for num in (20, 21):
        test_db.add(
            Memory(
                memory_group_id=group.memory_group_id,
                memory_type=MemoryType.SUMMARY,
                memory_content=f"summary-{num}",
                memory_start_num=num,
                memory_review_status=ReviewStatus.APPROVED,
                creator_type=Creator.AGENT,
                plugin_name="continuity",
            )
        )
    for num in range(1, 13):
        test_db.add(
            Memory(
                memory_group_id=group.memory_group_id,
                memory_type=MemoryType.FACT,
                memory_content=f"fact-{num}",
                memory_start_num=num,
                memory_review_status=ReviewStatus.APPROVED,
                creator_type=Creator.AGENT,
                plugin_name="glossary",
            )
        )
    test_db.commit()

    group_id = group.memory_group_id
    job_id = await create_job(
        async_test_db,
        TranslationJobCreate.model_validate(
            {
                "novel_id": novel.novel_id,
                "config": {"batch_size": 10},
                "inputs": {"memories": {"type": "memories", "memory_group_id": group_id}},
                "stages": [{"action": "translate", "config": {"model": "qwen-plus"}}],
            }
        ),
    )

    rows = await fetch_batch_memory_rows(
        async_test_db,
        job_id=job_id,
        min_chapter_num=20,
        max_chapter_num=22,
        memory_group_id=group_id,
    )
    fetched_summaries = [r.memory_start_num for r in rows if r.memory_type == MemoryType.SUMMARY]
    fetched_facts = [r.memory_start_num for r in rows if r.memory_type == MemoryType.FACT]
    # SQL pulls at most MAX_LOADED_SUMMARIES_PER_CHAPTER prior summaries (15..6) plus in-batch (21, 20).
    assert fetched_summaries == [21, 20, *range(15, 15 - MAX_LOADED_SUMMARIES_PER_CHAPTER, -1)]
    assert len(fetched_facts) == 12

    chapters = [(ch_start.chapter_id, 20), (ch_mid.chapter_id, 21), (ch_end.chapter_id, 22)]
    records = list(build_batch_memory_records(chapters, rows))
    for record, expected_summaries in zip(
        records,
        [
            list(range(15, 15 - MAX_LOADED_SUMMARIES_PER_CHAPTER, -1)),
            [20, *range(15, 15 - MAX_LOADED_SUMMARIES_PER_CHAPTER + 1, -1)],
            [21, 20, *range(15, 15 - MAX_LOADED_SUMMARIES_PER_CHAPTER + 2, -1)],
        ],
        strict=True,
    ):
        summary_nums = [m.memory_start_num for m in record.payload if m.memory_type == MemoryType.SUMMARY]
        fact_nums = [m.memory_start_num for m in record.payload if m.memory_type == MemoryType.FACT]
        assert summary_nums == expected_summaries
        assert len(summary_nums) == MAX_LOADED_SUMMARIES_PER_CHAPTER
        assert len(fact_nums) == 12

    # exclude_current_chapter=False includes ch 20 in the prior-summary limit for ch 20.
    rows_inclusive = await fetch_batch_memory_rows(
        async_test_db,
        job_id=job_id,
        min_chapter_num=20,
        max_chapter_num=22,
        memory_group_id=group_id,
        exclude_current_chapter=False,
    )
    records_inclusive = list(build_batch_memory_records(chapters, rows_inclusive, exclude_current_chapter=False))
    ch20_summaries = [m.memory_start_num for m in records_inclusive[0].payload if m.memory_type == MemoryType.SUMMARY]
    assert ch20_summaries == [20, *range(15, 15 - MAX_LOADED_SUMMARIES_PER_CHAPTER + 1, -1)]
