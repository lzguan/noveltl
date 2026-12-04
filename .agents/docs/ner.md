# NER Microservice Architecture & Studio Integration

Implemented on `master`: standalone `ner/` microservice (`ner-api`, `ner-worker`,
Alembic migrations, tests, Compose, CI, GHCR publish targets) and full Studio
editor-backend/frontend integration (`editor-backend/src/autolabels/ner/`,
[Autolabels UI](autolabels-ui.md)).

## Service split and topology

`ner/` is an independently deployable NER inference microservice backed by its own PostgreSQL 18 database (`ner-db`, plus tmpfs `ner-test-db` under the `test` profile in [compose.ner.yaml](../../compose.ner.yaml)). It builds two targets from one `ner/Dockerfile` sharing the `ner` Python package:

- **`ner-api` (HTTP target):** FastAPI + SQLAlchemy + psycopg + Alembic; does **not** install the `ml` dependency group (`torch`/`transformers`/`hf`).
- **`ner-worker` (ML target):** Installs the `ml` dependency group and bakes pinned HuggingFace model weights (`uer/roberta-base-finetuned-cluener2020-chinese`). Runs a standalone batch-agnostic consumer loop.

The two processes communicate exclusively through `ner-db` (no Redis or internal HTTP write API).

```mermaid
flowchart LR
    CONSUMER["Consumer (e.g. Studio backend / jobs-worker)"]

    subgraph NER["NER Stack"]
        NAPI["ner-api (FastAPI HTTP, no torch)"]
        NWRK["ner-worker (ML consumer + baked weights)"]
        NDB[("ner-db (PostgreSQL 18, JSONB)")]
        NAPI -->|"COPY FROM STDIN & keyset reads"| NDB
        NWRK -->|"claim items, commit results & TTL sweep"| NDB
    end

    CONSUMER -->|"GET /health, GET /models (ETag)"| NAPI
    CONSUMER -->|"POST /batches (JSONL stream)"| NAPI
    CONSUMER -->|"GET /batches/{id}, /results?afterSeq=, /pause, /resume, /cancel, DELETE"| NAPI
```

## PostgreSQL schema (`ner.models`)

Managed with Alembic (`alembic revision --autogenerate` + `alembic check` in tests). A batch is purely a grouping and lifecycle handle; `model_name` and `params` live per item so `ner-worker` is batch-agnostic.

- **`ner_batches`:** `batch_id` (UUID PK), `idempotency_key` (Text, nullable, UNIQUE), `state` (`'active' | 'paused' | 'cancelled'`, default `'active'`), `total` (Integer), `created_at`, `updated_at` (TIMESTAMPTZ).
- **`ner_items`:** Composite PK `(batch_id, seq)` (`batch_id` FK `ON DELETE CASCADE`), `item_id` (caller's row ID, `UNIQUE (batch_id, item_id)`), `model_name` (indexed text), `params` (JSONB, model-specific config without `modelName`), `text` (Text, kept until batch delete/TTL for debugging/retryability), `status` (`'pending' | 'running' | 'done' | 'failed'`), `labels` (JSONB), `warnings` (JSONB), `error` (Text), `created_at`, `updated_at`.
- **Indexes:** partial index on `(model_name, created_at, batch_id, seq) WHERE status = 'pending'`, and `(batch_id, status, seq)`.

### Atomic streaming upload (`COPY FROM STDIN`)

`POST /batches` runs inside a single Postgres transaction (MVCC isolates uncommitted rows without blocking `ner-worker`):
1. Check `Idempotency-Key` header; return existing committed batch if present.
2. Insert `ner_batches`, stream `request.stream()` line-by-line (with a per-chunk read timeout) into `psycopg` async `COPY ner_items (...) FROM STDIN`, validating each JSONL line before `write_row`.
3. Update `total` and `COMMIT` on clean EOF (`total > 0`), or `ROLLBACK` on disconnect, timeout, malformed JSONL, duplicate `item_id`, or empty stream.

## HTTP & JSONL contract

When `NER_API_KEY` is non-empty, all routes except `GET /health` require `Authorization: Bearer <NER_API_KEY>`. Batch routes return `Cache-Control: no-store`.

- **`GET /health`** (unauthenticated): runs `SELECT 1` on `ner-db`; returns `200 {"ok": true}` or `503`.
- **`GET /models`**: pure in-memory catalog returning `{ "models": [{ "name", "label", "description", "paramsSchema" }] }` with `ETag` / `If-None-Match` (`304`). `paramsSchema` is Pydantic's `model_json_schema(by_alias=True)` (Draft 2020-12); express field constraints in Pydantic types (e.g. `Annotated[str, Field(min_length=1, max_length=1)]` for separator keys) so JSON Schema captures them directly.
- **`POST /batches`** (`application/x-ndjson`, optional `Idempotency-Key`): each JSONL line is `{"id", "modelName", "params"?, "text"}` (`params` validated against `MODEL_SPECS_BY_NAME[modelName]`); returns `202 {"batchId", "status", "total"}`.
- **`GET /batches/{batchId}`**: derives `pending`, `running`, `done`, `failed`, `cancelled`, `total`, and `status` (`queued | running | paused | cancelled | completed`) from `ner_batches.state` + `ner_items`.
- **`POST /batches/{batchId}/pause` & `/resume`**: O(1) flips of `ner_batches.state` (`active <-> paused`, `409` if cancelled).
- **`POST /batches/{batchId}/cancel`**: O(1) flip of `ner_batches.state` to `'cancelled'` (in-flight `running` items finish normally; remaining `pending` items are derived as `'cancelled'` in status and `/results`).
- **`GET /batches/{batchId}/results?afterSeq=0`** (`application/x-ndjson`): keyset-paged streaming of the contiguous terminal prefix (`seq < MIN(unfinished seq)`) ordered by `seq ASC` (emitting `done`, `failed`, or derived `cancelled` when `batch.state == 'cancelled'`), usable incrementally while running or on completion without skipping out-of-order completions.
- **`DELETE /batches/{batchId}`**: `204` (`409` while any item is `running`, `404` if missing); cascades to `ner_items`.

## Consumer loop & `NERModel` contract (`ner-worker`)

- **Startup recovery:** `UPDATE ner_items SET status = 'pending' WHERE status = 'running'` so restarts lose zero already-committed items.
- **Batch-agnostic claiming:** Joins `ner_items` to `ner_batches` (`i.status = 'pending' AND b.state = 'active'`), picks the oldest pending item's `model_name`, and claims up to `NER_WORKER_CLAIM_SIZE` pending items for that model across all active batches using conditional `UPDATE ... WHERE status = 'pending' RETURNING ...` (no explicit DB locks).
- **Model-owned batch compatibility:** `NERModel.predict_batch(items: Sequence[InferenceInput[P]], *, batch_size: int) -> list[InferenceOutput]` accepts per-item `text` + `params` and returns per-item `InferenceOutput(labels, warnings, error)`.
  - For `cluener`, all params are pre-inference chunking config (`chunk_size`, `separators`, `force_chunk`), so chunks across all claimed items are length-sorted and batched into one `transformers.pipeline(chunk_texts, batch_size=...)` call.
  - Future models with inference-time params (e.g. GLiNER label sets) sub-group `items` internally by their batch-compatible key before running inference.
- **Fault isolation, threads & TTL sweep:** Per-item chunking/alignment errors fail only that item. `NER_TORCH_NUM_THREADS` ([config.py](../../ner/src/ner/config.py), [compose.ner.yaml](../../compose.ner.yaml)) caps PyTorch CPU threads in `ner-worker`. Every 5 minutes `ner-worker` sweeps completed/cancelled batches older than `NER_JOB_TTL_SECONDS` (default 24h).

## Studio integration & run lifecycle

Studio integrates via [editor-backend/src/autolabels/ner/](../../editor-backend/src/autolabels/ner/) (`catalog.py`, `client.py`, `processing.py`, `sweeper.py`, `tasks.py`) and dynamic `@rjsf/shadcn` forms in [AutoLabelParamsForm.tsx](../../editor-frontend/src/autolabels/runs/AutoLabelParamsForm.tsx) (see [Autolabels UI](autolabels-ui.md)):

- **Dynamic models & validation:** `catalog.py` lazily caches `GET /models` with TTL + `ETag` revalidation, validates user params locally against Draft 2020-12 `paramsSchema`, and refreshes once on cache miss or parse error.
- **Streaming submit & incremental ingest:** `processing.py` takes `async_sessionmaker[AsyncSession]` (short-lived sessions around NER HTTP calls), passes `auto_label_id` as `item.id` with a deterministic `Idempotency-Key`, persists `ner_batch_id` + `last_seq`, and ingests `/results?afterSeq=last_seq` via delayed Taskiq re-enqueues (`INITIAL_SYNC_DELAY = 2s`, `SYNC_POLL_DELAY = 5s`, `SYNC_ERROR_RETRY_DELAY = 15s`) plus a 1-minute cron sweeper (`ner/tasks.py`). Unfinished rows are marked failed on `404` (TTL expiry), and completed batches trigger best-effort `DELETE /batches/{batchId}`.
- **Lifecycle states:** `AutoLabelRun.status` (`active | paused | cancelled | complete | failed`) is tracked separately from `ner_sync_status` (`pending | running | done | failed`):
  - **Pause (`active → paused`):** If `ner_batch_id` exists, calls `POST /batches/{id}/pause` directly (`503` if unreachable); otherwise skips upload when `submit` sees `paused` (or pauses immediately after upload if paused mid-flight). Poller and sweeper do not poll paused runs.
  - **Resume (`paused → active`):** If `ner_batch_id` exists, calls `POST /batches/{id}/resume` and enqueues `sync`; if still `pending`, enqueues `submit`.
  - **Cancel (`active | paused → cancelled`):** Calls best-effort `POST /batches/{id}/cancel` when a batch exists, marks unfinished Studio items `failed`, and sets `ner_sync_status = done` immediately so polling stops (if `submit` is actively mid-upload, `submit` observes `cancelled` on release and cancels the new batch).

## Deferred extensions (non-goals for v1)

- Multi-worker claim leases (`claim_token` + expiration sweeper) for horizontal worker pools.
- Per-model worker containers via an optional `NER_WORKER_MODELS` filter on `ner_items.model_name` once a second heavy model exists.
- CUDA wheel build arg + GPU device auto-selection in `ner-worker`.
- Optional `SpooledTemporaryFile` buffering before `COPY` if ever deployed over slow WAN links.
