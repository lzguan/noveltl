import gzip
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import duckdb

from src.create_schema import create_schema
from src.ingest import available_kinds, load_staged, stage_file
from src.scripts.pull_reader_feedback import _format_until_slug, _parse_until_slug


def _write_jsonl_gz(path: Path, rows: list[dict[str, object]]) -> None:
    payload = b"".join(json.dumps(row, separators=(",", ":")).encode() + b"\n" for row in rows)
    path.write_bytes(gzip.compress(payload, mtime=0))


class AnalyticsLineageAndFeedbackTest(unittest.TestCase):
    def test_create_schema_upgrades_existing_reader_feedback_table_with_external_id(self) -> None:
        con = duckdb.connect()
        try:
            con.execute(
                """
                CREATE TABLE ingests (
                    ingest_id UUID PRIMARY KEY,
                    kind TEXT NOT NULL,
                    file_sha256 TEXT NOT NULL,
                    producer TEXT NOT NULL,
                    producer_version TEXT NOT NULL,
                    source JSON,
                    source_path TEXT,
                    loader_version TEXT NOT NULL,
                    loaded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (kind, file_sha256)
                );
                CREATE TABLE reader_feedback (
                    feedback_id UUID PRIMARY KEY,
                    ingest_id UUID NOT NULL REFERENCES ingests (ingest_id),
                    novel_id UUID NOT NULL,
                    chapter_id UUID NOT NULL,
                    chapter_num INTEGER NOT NULL,
                    content_hash TEXT NOT NULL,
                    external_version TEXT,
                    kind TEXT NOT NULL,
                    payload JSON NOT NULL,
                    client_hash TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL
                );
                """
            )
            create_schema(con)
            columns = {row[0] for row in con.execute("DESCRIBE reader_feedback").fetchall()}
            self.assertIn("external_id", columns)
            accept_columns = {row[0] for row in con.execute("DESCRIBE accepts").fetchall()}
            self.assertIn("target_chapter_content_id", accept_columns)
        finally:
            con.close()

    def test_stage_and_load_joins_reader_feedback_to_accepts_and_handles_legacy_files(self) -> None:
        kinds = available_kinds()
        con = duckdb.connect()
        try:
            create_schema(con)
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)

                job_id = str(uuid4())
                source_novel_id = str(uuid4())
                target_novel_id = str(uuid4())
                source_chapter_id = str(uuid4())
                target_chapter_id = str(uuid4())
                target_content_id = str(uuid4())
                stage_id = str(uuid4())
                accept_id = str(uuid4())
                task_id = str(uuid4())
                output_file_id = str(uuid4())

                job_export = tmp_path / "job_with_accept.jsonl.gz"
                _write_jsonl_gz(
                    job_export,
                    [
                        {
                            "type": "header",
                            "kind": "translation_job.v1",
                            "producer": {"name": "export_db", "version": "test", "source": {"database": "test"}},
                            "job_ids": [job_id],
                        },
                        {
                            "type": "job",
                            "job_id": job_id,
                            "novel_id": source_novel_id,
                            "status": "complete",
                            "config": {"batch_size": 10},
                            "start_chapter": 1,
                            "end_chapter": 1,
                            "condition": {"v": 1, "stages": []},
                            "created_at": "2026-12-25T00:00:00+00:00",
                            "stages": [{"stage_num": 1, "action": "translate", "config": {}}],
                        },
                        {
                            "type": "chapter",
                            "job_id": job_id,
                            "chapter_id": source_chapter_id,
                            "chapter_num": 1,
                            "chapter_title": "Ch 1",
                        },
                        {"type": "blob", "sha256": "abc", "kind": "text", "content": "Translated text"},
                        {
                            "type": "stream",
                            "job_id": job_id,
                            "chapter_id": source_chapter_id,
                            "stage": 1,
                            "stream": "chapter",
                            "data_name": "chapter",
                            "blob": "abc",
                            "task_id": task_id,
                            "output_file_id": output_file_id,
                        },
                        {
                            "type": "accept",
                            "accept_id": accept_id,
                            "job_id": job_id,
                            "stage_id": stage_id,
                            "stage_num": 1,
                            "source_chapter_id": source_chapter_id,
                            "target_novel_id": target_novel_id,
                            "target_chapter_id": target_chapter_id,
                            "target_chapter_num": 1,
                            "target_chapter_content_id": target_content_id,
                            "created_at": "2026-12-25T01:00:00+00:00",
                        },
                    ],
                )
                job_stage_dir = tmp_path / "stage_job"
                job_stage_dir.mkdir()
                counts = stage_file(
                    kinds["translation_job.v1"],
                    job_export,
                    job_stage_dir,
                    {
                        "ingest_id": str(uuid4()),
                        "file_sha256": "job-sha-1",
                        "source_path": "s3://analytics/exports/translation_job.v1/1.jsonl.gz",
                        "loader_version": "test",
                    },
                )
                self.assertEqual(counts["accepts"], 1)
                load_staged(con, kinds["translation_job.v1"], job_stage_dir)

                # Legacy translation_job.v1 without accept records stages cleanly with 0 accepts.
                legacy_job_id = str(uuid4())
                legacy_export = tmp_path / "job_without_accept.jsonl.gz"
                _write_jsonl_gz(
                    legacy_export,
                    [
                        {
                            "type": "header",
                            "kind": "translation_job.v1",
                            "producer": {"name": "export_db", "version": "test", "source": {"database": "test"}},
                            "job_ids": [legacy_job_id],
                        },
                        {
                            "type": "job",
                            "job_id": legacy_job_id,
                            "novel_id": source_novel_id,
                            "status": "complete",
                            "config": {"batch_size": 10},
                            "start_chapter": 2,
                            "end_chapter": 2,
                            "condition": {"v": 1, "stages": []},
                            "created_at": "2026-12-25T00:00:00+00:00",
                            "stages": [],
                        },
                    ],
                )
                legacy_stage_dir = tmp_path / "stage_legacy"
                legacy_stage_dir.mkdir()
                legacy_counts = stage_file(
                    kinds["translation_job.v1"],
                    legacy_export,
                    legacy_stage_dir,
                    {
                        "ingest_id": str(uuid4()),
                        "file_sha256": "job-sha-2",
                        "source_path": "s3://analytics/exports/translation_job.v1/2.jsonl.gz",
                        "loader_version": "test",
                    },
                )
                self.assertEqual(legacy_counts["accepts"], 0)
                load_staged(con, kinds["translation_job.v1"], legacy_stage_dir)

                # Feedback with externalId + legacy feedback without externalId
                fb_exact_id = str(uuid4())
                fb_fallback_id = str(uuid4())
                fb_export = tmp_path / "feedback.jsonl.gz"
                _write_jsonl_gz(
                    fb_export,
                    [
                        {
                            "feedbackId": fb_exact_id,
                            "novelId": str(uuid4()),
                            "externalId": target_novel_id,
                            "chapterId": str(uuid4()),
                            "chapterNum": 1,
                            "contentHash": "hash1",
                            "externalVersion": target_content_id,
                            "kind": "issue",
                            "payload": {"category": "typo"},
                            "clientHash": "client1",
                            "createdAt": "2026-12-25T02:00:00+00:00",
                        },
                        {
                            "feedbackId": fb_fallback_id,
                            "novelId": str(uuid4()),
                            "chapterId": str(uuid4()),
                            "chapterNum": 1,
                            "contentHash": "hash2",
                            "externalVersion": None,
                            "kind": "comment",
                            "payload": {"message": "Legacy row without externalId"},
                            "clientHash": "client2",
                            "createdAt": "2026-12-25T02:05:00+00:00",
                        },
                    ],
                )
                fb_stage_dir = tmp_path / "stage_fb"
                fb_stage_dir.mkdir()
                fb_counts = stage_file(
                    kinds["reader_feedback.v1"],
                    fb_export,
                    fb_stage_dir,
                    {
                        "ingest_id": str(uuid4()),
                        "file_sha256": "fb-sha-1",
                        "source_path": "s3://analytics/exports/reader_feedback.v1/1.jsonl.gz",
                        "loader_version": "test",
                    },
                )
                self.assertEqual(fb_counts["reader_feedback"], 2)
                load_staged(con, kinds["reader_feedback.v1"], fb_stage_dir)

                joined = con.execute(
                    """
                    SELECT rf.feedback_id::TEXT, a.job_id::TEXT, a.source_chapter_id::TEXT
                    FROM reader_feedback rf
                    JOIN accepts a
                      ON rf.external_version = a.target_chapter_content_id::TEXT
                      OR (rf.external_id = a.target_novel_id::TEXT AND rf.chapter_num = a.target_chapter_num)
                    """
                ).fetchall()
                self.assertEqual(joined, [(fb_exact_id, job_id, source_chapter_id)])
        finally:
            con.close()

    def test_until_slug_preserves_microseconds_and_parses_legacy_whole_second_keys(self) -> None:
        slug = _format_until_slug("2026-12-25T03:06:07.123456+00:00")
        self.assertEqual(slug, "2026-12-25T03-06-07.123456Z")
        self.assertEqual(
            _parse_until_slug(f"exports/reader_feedback.v1/{slug}.jsonl.gz"),
            datetime(2026, 12, 25, 3, 6, 7, 123456, tzinfo=UTC),
        )
        self.assertEqual(
            _parse_until_slug("exports/reader_feedback.v1/2026-12-25T03-06-07Z.jsonl.gz"),
            datetime(2026, 12, 25, 3, 6, 7, tzinfo=UTC),
        )
        self.assertIsNone(_parse_until_slug("exports/reader_feedback.v1/not-a-timestamp.jsonl.gz"))
