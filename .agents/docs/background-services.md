# Background services and stored files

Code checked 2026-12-22. Use each service's own worker and progress model when
debugging; the request-result cache is a different subsystem.

## Worker map

| Work | Queue | Broker DB setting (default) | Registration |
| --- | --- | --- | --- |
| Memory recording/conventions/naming | taskiq [memory-agent broker](../../editor-backend/src/memory/agent/broker.py) | `EDITOR_AGENT_DATABASE` (3) | [dispatch/taskiq_worker.py](../../editor-backend/src/memory/agent/dispatch/taskiq_worker.py) |
| Chapter translation | taskiq [translations broker](../../editor-backend/src/translations/broker.py) | `EDITOR_TRANSLATIONS_DATABASE` (4) | [actions package](../../editor-backend/src/translations/actions/__init__.py) |
| Label promotion | taskiq [jobs broker](../../editor-backend/src/jobs/broker.py) | `EDITOR_JOBS_DATABASE` (5) | [promotions/tasks.py](../../editor-backend/src/autolabels/promotions/tasks.py) |
| NER batch submit & result sync | taskiq [jobs broker](../../editor-backend/src/jobs/broker.py) | `EDITOR_JOBS_DATABASE` (5) | [ner/tasks.py](../../editor-backend/src/autolabels/ner/tasks.py) |
| Reader publishing | taskiq [jobs broker](../../editor-backend/src/jobs/broker.py) | `EDITOR_JOBS_DATABASE` (5) | [publishing/tasks.py](../../editor-backend/src/publishing/tasks.py) |
| Abandoned memory-job sweeper | taskiq [jobs broker](../../editor-backend/src/jobs/broker.py) | `EDITOR_JOBS_DATABASE` (5) | [sweeper_tasks.py](../../editor-backend/src/memory/agent/sweeper_tasks.py) |

All three taskiq brokers come from `make_jobs_broker` (Redis streams, consumer
group starting at `0-0` so work enqueued before the first worker start is
delivered). Periodic sweepers and delayed polls run on dedicated scheduler
containers (`jobs-scheduler` for promotion/NER/memory-job sweepers and
`translations-scheduler` for translation poll schedules in
[compose.editor.yaml](../../compose.editor.yaml)).

Defaults come from `RedisSettings(EditorConfig)` in
[config.py](../../editor-backend/src/config.py) (`EDITOR_` env prefix). Request-result
caching uses `EDITOR_REQUESTS_DATABASE` (2) via
[redis_conn.py](../../editor-backend/src/requests/redis_conn.py). Inspect service
persistence and worker logs for progress and failures.

- **Taskiq session pattern:** Multi-phase taskiq workers (`jobs-worker`,
  `memory-agent-worker`, `translations-worker`) inject `async_sessionmaker[AsyncSession]`
  and open short-lived sessions per phase/batch rather than holding DB
  connections across external HTTP/LLM I/O.
- **Worker concurrency:** `memory-agent-worker` runs one process with
  `--max-async-tasks 64` (concurrency is across jobs; a single memory job is
  [claimed sequentially](memory-jobs.md)). `translations-worker` runs one process
  with `--max-async-tasks 16` ([chapter translation](chapter-translation.md)).
- **API import isolation:** Taskiq dispatchers kick tasks by name with
  `AsyncKicker` so the API container does not pull in worker/agent SDKs.
- **Compose stacks:** [compose.yaml](../../compose.yaml) includes
  [compose.editor.yaml](../../compose.editor.yaml) (`.env.editor`),
  [compose.reader.yaml](../../compose.reader.yaml) (`.env.reader`), and
  [compose.ner.yaml](../../compose.ner.yaml) (`.env.ner`, where `ner-worker`
  lives). Local dev services build from their local Dockerfiles (production
  stacks under `deploy/` pull prebuilt GHCR images).
- **Observability (Logfire):** All `logfire` SDK imports are isolated in
  [logging_config.py](../../editor-backend/src/logging_config.py) (`logfire` in base
  dependencies for all 4 editor containers; `logfire[fastapi]` only in the `backend`
  group). `configure_logging(..., service_name=...)` uses `LogSettings`
  ([config.py](../../editor-backend/src/config.py): `LOGFIRE_TOKEN`,
  `LOGFIRE_ENVIRONMENT`, `LOGFIRE_SERVICE_NAME`), `send_to_logfire="if-token-present"`
  (disabled under pytest), `console=False`, and idempotent `LogfireLoggingHandler`.
  [main.py](../../editor-backend/src/main.py) wires `service_name="editor-api"` and
  `instrument_fastapi(app)` (excluding `/healthz`); `make_jobs_broker`
  ([jobs/broker.py](../../editor-backend/src/jobs/broker.py)) configures
  `service_name=f"{queue_name}-worker"` on `WORKER_STARTUP`.
  `deploy/editor/compose.yaml` passes `LOGFIRE_TOKEN` and `LOGFIRE_ENVIRONMENT` via
  `x-base-env`; `compose.yaml` passes optional `LOGFIRE_READ_TOKEN` to `dev` only.
- **Memory result sink:** Configured in
  [memory/agent/settings.py](../../editor-backend/src/memory/agent/settings.py) via
  `MEMORY_AGENT_LOG_DIR` and `MEMORY_AGENT_LOG_FILENAME`; it logs completed and
  skipped stages, not every failed task.

## Object storage and transaction ownership

The [files service](../../editor-backend/src/files/) stores immutable object metadata
in Postgres and bytes through `AsyncObjectStore` (`create`, `fetch`, `delete` in
[async_storage.py](../../editor-backend/src/files/async_storage.py), `AioS3ObjectStore`
using aiobotocore). Development Compose uses Garage as an S3-compatible store.
`get_async_object_store()` in
[dependencies.py](../../editor-backend/src/files/dependencies.py) constructs the
configured adapter from [files/config.py](../../editor-backend/src/files/config.py); it
keeps one session and opens a client per operation so it works across event
loops.

[upload_file](../../editor-backend/src/files/access.py) streams bytes into a new
namespaced UUID key without holding a DB session and returns an `UploadedFile`
descriptor (byte size, SHA-256, ETag). Callers then pass that descriptor to
[insert_file](../../editor-backend/src/files/access.py) to execute a Core SQL `INSERT`
into `stored_files` inside their transaction without committing or triggering
ORM autoflush. [fetch_file](../../editor-backend/src/files/access.py) passes raw
bytes through when `content_encoding is None`, streams bounded `chunk_size`
decompression via `zlib.decompressobj` (supporting multi-member streams and
rejecting truncated streams) when `content_encoding == "gzip"`, and raises
`ValueError` for unsupported encodings. The writer completes on context exit and
attempts multipart abort on failure. Object upload and database commit are
separate operations; rolling back SQL does not undo a completed object upload.

Translation tasks distinguish initial inputs, provider request/output handles,
and normalized stage-output artifacts. See
[chapter translation](chapter-translation.md) for output completeness checks.

Tests: [file access](../../editor-backend/tests/files/test_access.py) and
[async storage](../../editor-backend/tests/files/test_async_storage.py).
