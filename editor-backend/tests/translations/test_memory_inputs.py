from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from src.memory.models import Memory, MemoryGroup
from src.memory.types import Creator, MemoryType, ReviewStatus
from src.novels.models import Chapter, ChapterContent
from src.translations.actions.common.memory_inputs import build_batch_memory_records, fetch_batch_memory_rows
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
