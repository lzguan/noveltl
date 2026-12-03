# Background services and stored files

Code checked 2026-12-03. Use each service's own worker and progress model when
debugging; the request-result cache is a different subsystem.

## Worker map

| Work | Queue | Broker DB setting (default) | Registration |
| --- | --- | --- | --- |
| Filter runners (legacy sync) | Celery [filters](../../backend/src/filters/celery_app.py) | `STUDIO_FILTERS_DATABASE` (0) | [dispatch/celery.py](../../backend/src/filters/dispatch/celery.py) |
| Memory recording/conventions/naming | taskiq [memory-agent broker](../../backend/src/memory/agent/broker.py) | `STUDIO_AGENT_DATABASE` (3) | [dispatch/taskiq_worker.py](../../backend/src/memory/agent/dispatch/taskiq_worker.py) |
| Chapter translation | taskiq [translations broker](../../backend/src/translations/broker.py) | `STUDIO_TRANSLATIONS_DATABASE` (4) | [actions package](../../backend/src/translations/actions/__init__.py) |
| Label promotion | taskiq [jobs broker](../../backend/src/jobs/broker.py) | `STUDIO_JOBS_DATABASE` (5) | [promotions/tasks.py](../../backend/src/autolabels/promotions/tasks.py) |
| NER batch submit & result sync | taskiq [jobs broker](../../backend/src/jobs/broker.py) | `STUDIO_JOBS_DATABASE` (5) | [ner/tasks.py](../../backend/src/autolabels/ner/tasks.py) |
| Reader publishing | taskiq [jobs broker](../../backend/src/jobs/broker.py) | `STUDIO_JOBS_DATABASE` (5) | [publishing/tasks.py](../../backend/src/publishing/tasks.py) |

All three taskiq brokers come from `make_jobs_broker` (Redis streams, consumer
group starting at `0-0` so work enqueued before the first worker start is
delivered). Periodic sweepers and delayed polls run on dedicated scheduler
containers (`jobs-scheduler` for promotion/NER sweepers and
`translations-scheduler` for translation poll schedules in
[compose.studio.yaml](../../compose.studio.yaml)).

Defaults come from `RedisSettings(StudioConfig)` in
[config.py](../../backend/src/config.py) (`STUDIO_` env prefix). Request-result
caching uses `STUDIO_REQUESTS_DATABASE` (2) via
[redis_conn.py](../../backend/src/requests/redis_conn.py). None of these workers
use a Celery result backend — inspect service persistence and worker logs for
progress and failures.

- **Taskiq session pattern:** Multi-phase taskiq workers (`jobs-worker`,
  `memory-agent-worker`, `translations-worker`) inject `async_sessionmaker[AsyncSession]`
  and open short-lived sessions per phase/batch rather than holding DB
  connections across external HTTP/LLM I/O.
- **Worker concurrency:** `memory-agent-worker` runs one process with
  `--max-async-tasks 64` (concurrency is across jobs; a single memory job is
  [claimed sequentially](memory-jobs.md)). `translations-worker` runs one process
  with `--max-async-tasks 16` ([chapter translation](chapter-translation.md)).
  `filters` remains on a sync Celery prefork worker (concurrency 2) because it is
  unused and deferred from the async migration.
- **API import isolation:** Taskiq dispatchers kick tasks by name with
  `AsyncKicker` so the API container does not pull in worker/agent SDKs.
- **Compose stacks:** [compose.yaml](../../compose.yaml) includes
  [compose.studio.yaml](../../compose.studio.yaml) (`.env.studio`),
  [compose.reader.yaml](../../compose.reader.yaml) (`.env.reader`), and
  [compose.ner.yaml](../../compose.ner.yaml) (`.env.ner`, where `ner-worker`
  lives). Test DB/Redis services stay under the `test` profile. App services use
  `pull_policy: missing` with `build:` targets.
- **Memory result sink:** Configured in
  [memory/agent/settings.py](../../backend/src/memory/agent/settings.py) via
  `MEMORY_AGENT_LOG_DIR` and `MEMORY_AGENT_LOG_FILENAME`; it logs completed and
  skipped stages, not every failed task.

## Object storage and transaction ownership

The [files service](../../backend/src/files/) stores immutable object metadata
in Postgres and bytes through `AsyncObjectStore`
([async_storage.py](../../backend/src/files/async_storage.py), `AioS3ObjectStore`
using aiobotocore). Development Compose uses Garage as an S3-compatible store.
`get_async_object_store()` in
[dependencies.py](../../backend/src/files/dependencies.py) constructs the
configured adapter from [files/config.py](../../backend/src/files/config.py); it
keeps one session and opens a client per operation so it works across event
loops. The sync `S3ObjectStore` ([storage.py](../../backend/src/files/storage.py))
is still used by [export_db.py](../../backend/scripts/export_db.py) and shares
upload/ETag helpers with `async_storage.py`.

[upload_file](../../backend/src/files/access.py) streams bytes into a new
namespaced UUID key without holding a DB session and returns an `UploadedFile`
descriptor (byte size, SHA-256, ETag). Callers then pass that descriptor to
[insert_file](../../backend/src/files/access.py) to execute a Core SQL `INSERT`
into `stored_files` inside their transaction without committing or triggering
ORM autoflush. The writer completes on context exit and attempts multipart abort
on failure. Object upload and database commit are separate operations; rolling
back SQL does not undo a completed object upload.

Translation tasks distinguish initial inputs, provider request/output handles,
and normalized stage-output artifacts. See
[chapter translation](chapter-translation.md) for output completeness checks.

Tests: [file access](../../backend/tests/files/test_access.py),
[async storage](../../backend/tests/files/test_async_storage.py), and legacy
[sync storage](../../backend/tests/files/test_storage.py).
