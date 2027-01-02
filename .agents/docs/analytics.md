# Analytics store

Standalone project in [analytics/](../../analytics/) with no NovelTL imports:
a local DuckDB file (`analytics/.data/store.duckdb`, overridable via `ANALYTICS_DB_PATH`), filled from export files
that producers write to the Garage bucket `analytics`. Plain SQL, no ORM.
Evaluation directions are in [evaluation plans](evaluation-plans.md).

## Source map

| Concern | Code |
| --- | --- |
| Producer: finished translation jobs to JSONL | [export_db.py](../../editor-backend/scripts/export_db.py) |
| Producer: reader feedback NDJSON export pull | [pull_reader_feedback.py](../../analytics/src/scripts/pull_reader_feedback.py) |
| Connection (local `store.duckdb`) | [connection.py](../../analytics/src/connection.py) |
| Store DDL (`translation_job.v1` + `reader_feedback`) | [create_tables.sql](../../analytics/src/sql/create_tables.sql), applied by [create_schema.py](../../analytics/src/create_schema.py) |
| Loader runner | [ingest.py](../../analytics/src/ingest.py) |
| Per-kind record-to-table SQL (`translation_job.v1`, `reader_feedback.v1`) | [sql/kinds/](../../analytics/src/sql/kinds/) |
| Read helper for evals | [chapters.py](../../analytics/src/chapters.py) |
| First Pydantic Evals eval | [pronoun_judge.py](../../analytics/src/evals/pronoun_judge.py) |

## Flow

1. Producers write gzipped JSONL files to `exports/<kind>/<until>.jsonl.gz` (or local files):
   - `translation_job.v1`: `editor-backend/: uv run python scripts/export_db.py` (also supports `--out <dir>`). Exports jobs whose tasks are all complete and whose IDs are absent from previous export headers (explicit `--since` bypasses this check). Records: `header` (producer, git version with `-dirty`, watermark, job ids), then per job `job` (config, normalized `condition`), `chapter`, `blob` (`sha256`, `kind`, `content`; hash covers kind, NUL, and UTF-8 content, JSON as sorted compact JSON; once per run), `stream` (stage, stream, `data_name`, blob hash, task and output-file ids), and `accept` (`6_accepts.sql` → `accepts`, mapping `source_chapter_id` and `stage_id` to `target_novel_id`, `target_chapter_id`, `target_chapter_num`, and `target_chapter_content_id`).
   - `reader_feedback.v1`: `analytics/: uv run python -m src.scripts.pull_reader_feedback` logs into `reader-backend` (`/admin/login` or `--token`), fetches `/admin/feedback/export` NDJSON (`--since`/`--until`, including `externalId` from `reader_novels.external_id`), and writes deterministic (`mtime=0`) gzipped NDJSON locally (`--output`) or uploads to microsecond-precision `exports/reader_feedback.v1/<until>.jsonl.gz` (skipping upload when 0 rows, backward-compatible with legacy whole-second slugs). `reader_feedback` joins back to translation jobs/chapters via `reader_feedback.external_version = accepts.target_chapter_content_id::TEXT` (or `reader_feedback.external_id = accepts.target_novel_id::TEXT` + `chapter_num`).
2. `analytics/: uv run python -m src.ingest [kind ...]` lists `exports/<kind>/`,
   skips keys already in `ingests.source_path`, downloads and hashes each new
   file, and skips (with a warning) content whose hash is already loaded under
   another key. `ingest_id` is uuid5 of kind and file hash.
3. A local in-memory DuckDB loads the file as `records` (`read_ndjson_objects`,
   column `j`) and runs each `<order>_<table>.sql` SELECT in the kind folder,
   writing Parquet to `analytics/.data/staging/<ingest_id>/`. `$name` parameters are bound locally.
4. One transaction against local `store.duckdb` runs `INSERT INTO <table> BY NAME SELECT *
   FROM read_parquet(?) ON CONFLICT DO NOTHING` per table in file order
   (foreign keys first; `reader_feedback` deduplicates on `feedback_id`), then staging is deleted.

A new source is a kind folder plus DDL, as long as it is JSONL. The store is
meant to be rebuildable from the bucket rather than migrated.

## Local DuckDB notes

- Python needs `pytz` to fetch `TIMESTAMPTZ` values.
- DuckDB files allow a single writer process at a time; run one loader at a time
  (and pass `read_only=True` to `connect()` if reading concurrently).

## Known limits

- `jobs.job_id` is the key, so a later re-export of the same job is ignored.
- Not exported: token usage and `finish_reason` (the backend does not record
  them), unfinished or failed jobs, memory groups.
- Every stage's output passes its inputs through, so streams for stage N>0
  repeat stage 0's inputs; stage 0 is what the model saw.
- `condition_hash` is the sha256 of the condition JSON as exported, so it
  changes if the exporter's normalization changes.
