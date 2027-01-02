import gzip
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from scripts.export_db import dump_translation_jobs
from src.files.access import insert_file, upload_file
from src.lib.aiter import as_async_iter
from src.novels.models import Chapter, ChapterContent
from src.translations.jsonl import encode_translation_record
from src.translations.models import (
    TranslationBatch,
    TranslationChapterAccept,
    TranslationChapterOutput,
    TranslationJob,
    TranslationJobChapter,
    TranslationStage,
    TranslationTask,
)
from src.translations.records import ChapterRecord
from src.translations.types import TranslationTaskStatus as State
from test_support.test_data.scenarios import DatabaseScenario
from tests.files.test_access import MemoryObjectStore


async def test_export_db_handles_deleted_chapters_without_key_error(
    test_db: Session,
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
) -> None:
    novel = sample_scenario.novels["novel_1"]
    store = MemoryObjectStore()

    deleted_chapter_id = uuid4()
    job = TranslationJob(
        novel_id=novel.novel_id, config={"batch_size": 10, "start_chapter_num": 1, "end_chapter_num": 2}
    )
    test_db.add(job)
    test_db.flush()
    stage = TranslationStage(job_id=job.job_id, stage_num=0, action="load_inputs", config={"inputs": {}})
    batch = TranslationBatch(job_id=job.job_id, batch_num=0)
    test_db.add_all([stage, batch])
    test_db.flush()

    raw = gzip.compress(
        encode_translation_record(
            ChapterRecord(chapter_id=deleted_chapter_id, stream="chapter", payload="Deleted body")
        ),
        mtime=0,
    )
    uploaded = await upload_file(
        store,
        as_async_iter([raw]),
        storage_name="default",
        bucket="noveltl",
        namespace="translations",
        content_type="application/jsonl",
        content_encoding="gzip",
    )
    file_id = await insert_file(async_test_db, uploaded)
    await async_test_db.commit()

    task = TranslationTask(
        stage_id=stage.stage_id,
        batch_id=batch.batch_id,
        status=State.COMPLETE,
        output_file_id=file_id,
    )
    test_db.add(task)
    test_db.commit()

    now = datetime.now(UTC)
    records = [record async for record in dump_translation_jobs(test_db, store, [job.job_id], since=now, until=now)]
    chapter_records = [r for r in records if r["type"] == "chapter"]
    assert chapter_records == [
        {
            "type": "chapter",
            "job_id": str(job.job_id),
            "chapter_id": str(deleted_chapter_id),
            "chapter_num": 0,
            "chapter_title": None,
        }
    ]


async def test_export_db_emits_accept_lineage_records_for_exported_jobs(
    test_db: Session,
    async_test_db: AsyncSession,
    sample_scenario: DatabaseScenario,
) -> None:
    source_novel = sample_scenario.novels["novel_1"]
    target_novel = sample_scenario.novels["novel_2"]
    source_chapter = sample_scenario.chapters["chapter_1"]
    source_content = sample_scenario.contents["chapter_1_v2"]
    store = MemoryObjectStore()

    target_chapter = Chapter(novel_id=target_novel.novel_id, chapter_num=1, chapter_title="Translated Ch 1")
    test_db.add(target_chapter)
    test_db.flush()
    target_content = ChapterContent(
        chapter_id=target_chapter.chapter_id,
        chapter_content_version=1,
        chapter_content_text="Translated body",
    )
    test_db.add(target_content)
    test_db.flush()

    job = TranslationJob(
        novel_id=source_novel.novel_id,
        config={"batch_size": 10, "start_chapter_num": 1, "end_chapter_num": 2},
    )
    test_db.add(job)
    test_db.flush()
    stage = TranslationStage(
        job_id=job.job_id,
        stage_num=1,
        action="translate",
        config={"model": "qwen-plus"},
    )
    batch = TranslationBatch(job_id=job.job_id, batch_num=0)
    test_db.add_all([stage, batch])
    test_db.flush()
    test_db.add(
        TranslationJobChapter(
            job_id=job.job_id,
            chapter_id=source_chapter.chapter_id,
            source_chapter_content_id=source_content.chapter_content_id,
            batch_id=batch.batch_id,
            chapter_num=source_chapter.chapter_num,
        )
    )
    test_db.flush()
    test_db.add(
        TranslationChapterOutput(
            stage_id=stage.stage_id,
            chapter_id=source_chapter.chapter_id,
            job_id=job.job_id,
            translated_title="Translated Ch 1",
            translated_text="Translated body",
        )
    )
    test_db.flush()
    accept = TranslationChapterAccept(
        stage_id=stage.stage_id,
        source_chapter_id=source_chapter.chapter_id,
        target_chapter_content_id=target_content.chapter_content_id,
    )
    test_db.add(accept)

    raw = gzip.compress(
        encode_translation_record(
            ChapterRecord(chapter_id=source_chapter.chapter_id, stream="chapter", payload="Translated body")
        ),
        mtime=0,
    )
    uploaded = await upload_file(
        store,
        as_async_iter([raw]),
        storage_name="default",
        bucket="noveltl",
        namespace="translations",
        content_type="application/jsonl",
        content_encoding="gzip",
    )
    file_id = await insert_file(async_test_db, uploaded)
    await async_test_db.commit()

    test_db.add(
        TranslationTask(
            stage_id=stage.stage_id,
            batch_id=batch.batch_id,
            status=State.COMPLETE,
            output_file_id=file_id,
        )
    )
    test_db.commit()

    now = datetime.now(UTC)
    records = [record async for record in dump_translation_jobs(test_db, store, [job.job_id], since=now, until=now)]
    accept_records = [r for r in records if r["type"] == "accept"]
    assert accept_records == [
        {
            "type": "accept",
            "accept_id": str(accept.accept_id),
            "job_id": str(job.job_id),
            "stage_id": str(stage.stage_id),
            "stage_num": 1,
            "source_chapter_id": str(source_chapter.chapter_id),
            "target_novel_id": str(target_novel.novel_id),
            "target_chapter_id": str(target_chapter.chapter_id),
            "target_chapter_num": 1,
            "target_chapter_content_id": str(target_content.chapter_content_id),
            "created_at": accept.created_at.isoformat(),
        }
    ]
