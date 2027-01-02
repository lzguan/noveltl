import gzip
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from scripts.export_db import dump_translation_jobs
from src.files.access import insert_file, upload_file
from src.lib.aiter import as_async_iter
from src.translations.jsonl import encode_translation_record
from src.translations.models import (
    TranslationBatch,
    TranslationJob,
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
    job = TranslationJob(novel_id=novel.novel_id, config={"batch_size": 10, "start_chapter_num": 1, "end_chapter_num": 2})
    test_db.add(job)
    test_db.flush()
    stage = TranslationStage(job_id=job.job_id, stage_num=0, action="load_inputs", config={"inputs": {}})
    batch = TranslationBatch(job_id=job.job_id, batch_num=0)
    test_db.add_all([stage, batch])
    test_db.flush()

    raw = gzip.compress(
        encode_translation_record(ChapterRecord(chapter_id=deleted_chapter_id, stream="chapter", payload="Deleted body")),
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
    records = [
        record async for record in dump_translation_jobs(test_db, store, [job.job_id], since=now, until=now)
    ]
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
