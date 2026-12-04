# Translations

- [UI layout](ui-layout.md): Proposed editor panel, job creation dialog, and batch controls.
- The sections below describe the implemented backend pipeline and artifact contract.

## Translation stage artifact contract

Normalized stage artifacts use JSONL records keyed by `TranslationDataKey`
(`editor-backend/src/translations/types.py`). Every key contains:

- `chapter_id`: the source chapter UUID from the job's chapter associations.
- `data_name`: the component type, currently `chapter` or `memories`.

The owning task and its file reference supply job, batch, and stage scope.
Those identifiers do not need to be repeated in each record. A key identifies
one complete component: chapter text or a collection of memories. An empty
memory collection is a present component; a missing record is not.

## Producer requirements

Before publishing a completed stage output, validate that:

- Every chapter ID belongs to the task's batch.
- Every `(chapter_id, data_name)` key is unique within the artifact.
- For every chapter in the batch, the component set equals the action
  signature's `output_types`: no missing or unexpected components.
- Each payload is valid for its declared `data_name`.

Deleting a source chapter or its pinned content revision cascades to its
`TranslationJobChapter` association. The job, batches, stages, and tasks remain;
affected jobs may fail validation or preparation after their source set changes.

Record ordering carries no meaning. If multiple inference requests contribute
to a component, the action assembles their results before publishing that
component. Model calls and carried-forward data are both subject to the same
output contract.

## Consumer requirements

The next stage reads the preceding task's completed output for the same batch
and selects components by chapter ID and its action's `input_types`. Extra
components produced by the preceding action may be ignored; required components
must be present. The first stage builds its required components from the job's
pinned source revisions and configured memory retrieval.

An action may explicitly attach data outside its declared inputs, as
`combine_chapter` does when attaching the pinned source chapter to memories.
Such behavior belongs to that action's implementation, rather than implicit
fallback to arbitrary earlier stage outputs.

## Provider boundary and implementation status

Translation stages support `qwen-plus`, `qwen-flash`, and
`deepseek/deepseek-v4.1-flash` through OpenRouter. Configure `OPENROUTER_API_KEY`
on the translations worker; `OPENROUTER_API_URL` defaults to
`https://openrouter.ai/api/v1`. The stage model uses the normal model slug,
without the catalog's `:batch` suffix.

OpenRouter reuses the OpenAI chat batch codec. Its client streams the prepared
JSONL requests into the provider's inline batch envelope, with metadata before
the request array. A completed batch remains pending until its results are
available. The batch ID doubles as the persisted output handle; finalization
retrieves the batch again and emits its result entries as JSONL. Retrieval
currently buffers OpenRouter's inline response before yielding the entries.
No provider response or client instance must survive between worker processes.
OpenRouter retains results for 30 days; finalize completed jobs before expiry.

Provider request keys identify individual inference calls and may include
request or chunk identifiers. `BatchLineCodec[KeyT]` remains generic; it does
not require request keys to equal stored component keys. Provider input JSONL
also follows the provider's format, rather than this normalized artifact contract.

The key and record types are implemented in `editor-backend/src/translations/types.py`
and `editor-backend/src/translations/records.py`. Each line contains `chapter_id`,
`data_name`, and `payload`. `TranslationRecord` discriminates on `data_name`:

- `chapter`: the payload is the complete chapter text as a string.
- `memories`: the payload is a list of snapshots using the existing `Memory`
  schema, whose `plugin_name` identifies the owning plugin. The shared record
  format does not include plugin-specific fields such as glossary terms.

The same record schemas apply to the initial canonical artifact and each task's
normalized output. They do not describe `input_file_id`, which holds vendor JSONL.
Record keys are available through the non-serialized `key` property.

`jsonl.encode_translation_record(record)` emits UTF-8 JSON and a trailing newline,
retaining Python field names, including in reused memory schemas.
`jsonl.iter_translation_records(chunks)` reads arbitrary byte chunks and validates
each record. It accepts CRLF and a final record without a newline, rejects blank
or malformed lines, and propagates download errors. Empty streams yield no records.
`validation.validate_output_records(records, chapter_ids=..., output_types=...)`
checks chapter membership, component types, unique keys, and completeness while
yielding records. It retains only keys. Callers must exhaust it inside the upload
context before publishing the artifact, since missing components raise an error
only at exhaustion. Source errors propagate to the caller.

## Job control API

`GET /translation-jobs/actions` requires authentication and returns an `actions`
list for the pipeline builder. Each entry includes `name`, `label`, `inputTypes`,
`outputTypes`, `allowedAsFirstStage`, and `configSchema`. Input and output lists
come from the action signatures; configuration JSON Schemas come from the actual
stage config types in validation mode, with camelCase property names. Any `$defs`
and local references remain within the returned standalone schema.

Compatibility requires the next action's inputs to be a subset of the preceding
outputs. First-stage eligibility is a separate restriction: `combine_chapter`
requires a predecessor. Memory-consuming first stages also require a selected
memory group, as enforced by job creation. The metadata does not encode this
cross-field rule in the config schema. `combine_chapter` currently accepts an
empty config object and rejects extra properties, so its form has no configurable fields.

Translation jobs are exposed under `/translation-jobs`. Creation (`POST`) and
job progress (`GET /{jobId}`) require edit access to the source novel, as do all
controls. Progress includes stages, batches, task states, errors, and lease expiry;
claim tokens remain internal.

Job controls are `POST /{jobId}/start`, `/resume-all`, `/cancel-all`, and `/retry-all`.
The public creation request uses stages shaped as `{action: string, config: object}`
so clients can build forms from action metadata without a generated action union.
The route validates this envelope into the internal `TranslationJobCreate` model
before calling the creation service. Action-specific defaults, config validation,
and pipeline compatibility remain enforced; validation errors return HTTP 422.
The top-level novel ID, chapter range, batch size, and one-to-five stage limit
remain typed in OpenAPI. An omitted stage config defaults to an empty object,
which still has to pass that action's config validation.

The viewer uses `GET /translation-jobs?novelId=...&offset=0&limit=5` for a
novel-scoped job page with SQL-aggregated progress and stage configurations.
`GET /{jobId}/batches?offset=0&limit=5` returns the job summary, a page of batches
with their task details, and the server observation time for lease comparisons.
Both endpoints require novel edit access, return `{items, total, ...}`, and bound
`limit` to 1–50. They never load individual chapter associations. UUID ordering
is stable but not chronological; jobs currently have no creation timestamp.
The existing full-detail endpoint remains available to other consumers.

Individual batch controls are `POST /{jobId}/batches/{batchId}/start`, `/resume`,
`/cancel`, and `/retry`.
Start queues first-stage READY tasks. Resume locates the first unfinished task in
each nonfailed batch, skipping live leases. Retry skips live leases and completed
batches, clears failures on unfinished tasks, and restores the current step's
expected state. Reusable provider IDs and artifacts are retained; missing required
IDs/files cause retry to back up to an earlier step. Retrying interrupted submission
can still duplicate a provider job.

`actions.registry.last_step(action, state)` resolves an `ActionStep` from callback
registration, including its expected/during/finish states and dispatcher. At shared
boundaries, expected states take precedence (PROCESSING selects polling). COMPLETE
has no remaining step; WAITING resolves to the action's first step.

Cancellation clears claims and marks every unfinished task failed without changing
its lifecycle state. Each control uses one guarded `UPDATE ... RETURNING`, then
commits before dispatching. Resume/retry derive restart states in SQL from callback
registrations and compare the task's observed state, claim, lease, and failure fields
before changing it. Exitpoint updates only an unclaimed, nonfailed next task.
Neither path uses `SELECT ... FOR UPDATE`; PostgreSQL still takes ordinary write
locks for updates. Cleared claim tokens prevent old workers from committing.
Pruning publishes its initial batch artifact before finishing the task claim in the
same transaction, so a lost claim rolls publication back. Provider work is not cancelled.

State changes commit before dispatch. Responses report affected batch IDs, queued
task IDs, and dispatch-failed task IDs separately. A queue failure leaves committed
state resumable; it does not falsely mark work queued or reset completed work.

## Callback claims

`new_func(expect=..., during=..., finish=..., lease_seconds=300)` registers a
callback receiving `ActionTaskContext`; the queued callable still receives only
the task UUID. The wrapper commits a claim token and expiry before running the
callback, then commits callback writes and the `finish` state before dispatch.
An active claim, failed task, or incompatible state prevents execution. Expired
claims in the declared `during` state can be replaced by a fresh token.

Callbacks can mutate their task's output fields and use `context.db`. The wrapper
owns status, failure, and claim fields, as well as commit/rollback. Exceptions
roll back callback writes; a still-owned, unexpired claim records `failed_at` and
`error`, retaining the `during` state and clearing the claim. Lost owners cannot
commit completion or record failure over a replacement worker.

Renewal is cooperative, following the memory worker's pattern. Call
`context.renew_lease()` between units of long work, before expiry. It uses a fresh
transaction, so call it before flushing or locking the task row in the callback
session. Choose a lease long enough for the longest individual blocking operation.
There is no background heartbeat. Completion checks database wall-clock time,
not the callback transaction's start time.

These claims fence database completion, not external provider/S3 side effects.
Exitpoint requires the current task to be complete and not failed. It marks the
next task in the same batch READY, commits, then dispatches that action's
entrypoint. Retrying exitpoint can redispatch an already-ready task after a queue
failure; it does not reset running, completed, claimed, or failed tasks.

`new_func` and `new_poll` accept an optional `name` for a stable Celery task name.
When omitted, the name remains the callback's module plus qualified function name.

`new_poll` accepts the same state/lease parameters plus `interval_seconds`.
Its callback returns `False` while pending: the wrapper restores `expect`,
sets `next_poll_at` using database time plus the interval, releases the claim,
commits, and queues the same callback with a countdown. Claims require that
`next_poll_at` be absent or within `POLL_GATE_SLACK` of being due; a duplicate
message arriving well before the deadline exits without rescheduling. The slack
covers disagreement between the clocks of the publishing and consuming workers,
since a lost claim ends the polling chain.
Resume/retry preserve the deadline when remaining in the same step and dispatch
for that deadline, allowing recovery when the original queued message was lost.
Deadlines are stored in database time, so dispatch converts one to a remaining
duration in SQL: step dispatchers accept a delay rather than an absolute time,
which keeps a database timestamp from being compared against a worker's clock.
Advancing or resetting to a different step clears the deadline.
Returning `True` commits `finish` and dispatches the next callback. Exceptions
use the same failure handling as `new_func`. Workers do not wait between polls.
Recovery dispatch is exposed through the job control API described above.

## Plain translation preparation

`actions.translate.prepare` is a module-level callback decorated with
`callbacks.new_func`. Its module constructs one `CeleryActionCallbacks` instance.
At execution time, preparation resolves the codec from the stage's model, obtains
the store through `files.dependencies.get_object_store`, and reads storage name
and bucket from file settings. Submission and polling follow preparation.

The translation Celery app includes `src.translations.actions` during worker
startup. That package imports the action modules, then populates the shared
`actions.registry.ACTION_CALLBACKS` dictionary. Registration does not create an
S3 client or perform database/network calls. The broker uses
`TRANSLATIONS_DATABASE` (default Redis database 4), separately from other workers.

The stage uses `TranslateConfig`: an explicit model name, a target language
(English by default), optional instructions, temperature, and maximum output
tokens. Job creation stores this typed config as JSON.

On the first stage, preparation reads pinned chapter-content revisions directly.
On subsequent stages, it requires the previous task's complete normalized output,
validates that artifact, and selects its chapter records. No initial artifact is
required. Each chapter becomes one provider-neutral inference request with a
`TranslationDataKey`; only the resolved codec handles vendor formatting.

The encoded requests are written incrementally to a temporary file, then uploaded
through the existing readable-file accessor. Successful preparation stores
`input_file_id` and transitions to PREPARED through the claim wrapper. It does not
write `output_file_id` or submit a provider job.

`submit` claims PREPARED as SUBMITTING, streams the stored vendor input through
`BatchJobClient.create_batch_job`, then stores `provider_batch_id` and commits
PROCESSING before dispatching `poll`. Client factories are resolved through
`clients.registry.BATCH_CLIENT_FACTORIES`, keyed by model. Qwen settings and its
SDK adapter load only when a worker resolves the client, not when Uvicorn imports
the app. Both supported models use the cached Qwen client.

`poll` checks the saved provider ID once. Pending jobs reschedule after 60 seconds;
completion saves `provider_output_id` and transitions to PROCESSED. Provider
failures and transport exceptions record failure without automatic retry.
`finalize` claims PROCESSED as FINALIZING, downloads the provider output, frames
its byte chunks into JSONL lines, and decodes them with the configured codec.
Every successful chapter becomes a normalized `ChapterRecord`. Failed items,
malformed records, unexpected keys, duplicates, and missing chapters fail the
task without publishing an output file reference. Validated records are written
incrementally to a temporary file before uploading through the file accessor.
Only after upload succeeds does the wrapper commit `output_file_id` and COMPLETE,
then invoke exitpoint to ready and dispatch the next stage for this batch.
Download/upload failures retain FINALIZING with failure details; after recovery
clears the failure, finalization can restart without resubmitting inference.

Submission is not exactly-once: a provider may accept a job before the worker
loses its response or database commit. SUBMITTING identifies that ambiguous
step, but retrying an expired submission can create another provider job.
Provider idempotency and reconciliation remain future work.

## Memory pruning

`actions.prune_memories` registers its own prepare/submit/poll/finalize callbacks.
`PruneMemoriesConfig` specifies the model, prompt instructions, inference options,
and the same memory retrieval filters as translation with memories. A first-stage
pruner requires a memory group; later stages consume their predecessor's artifact.

For stage zero, preparation saves canonical chapter/memory pairs in the batch's
nullable `initial_file_id` and vendor requests in the task's `input_file_id`.
Both references commit only after both uploads succeed. An existing initial
artifact is reused when rebuilding requests. Candidate list indices become the
model-facing IDs; the saved snapshots retain their real memory IDs and contents.

Finalization decodes strict integer-array selections and matches them against the
initial artifact or previous-stage output, never a fresh memory query. Invalid
indices, failed requests, duplicate keys, and missing results fail the task.
Only selected `MemoriesRecord`s are published, in original candidate order;
empty selections are valid. Completion advances the next task through exitpoint.

## Translation with memories

`translate_with_memories` shares the translate callback chain and provider adapters.
Its typed config extends `TranslateConfig` with `memory_group_id`, optional
`plugin_names`/`memory_types`, and `exclude_current_chapter` (default true).
Stage zero requires a memory group belonging to the job's novel. Preparation
reads pinned chapter text and queries active memories for the batch, excluding
rejected memories and, by default, those starting at the current chapter.
Later stages read chapter/memory pairs exclusively from the preceding completed
artifact; retrieval options apply only to stage zero.

Preparation matches records by chapter ID, formats memories using the shared
formatter's default fields, and submits one chapter translation request per pair.
Finalization publishes chapter records only. Both action names resolve to the
same callback chain; the stage action selects config and input handling.

## Chapter combination

`actions.combine_chapter.combine` is a deterministic callback registered at worker
startup. It transitions READY → FINALIZING → COMPLETE in one claimed invocation.
It requires the immediately preceding stage's completed output for the same batch,
validates that stage's full output signature, and preserves its memory records.
It attaches chapter text from the job's pinned source revisions, ignoring any
chapter text in the previous output. The combined artifact must contain exactly
one chapter and one memories record per batch chapter before it is uploaded.
Successful completion stores `output_file_id` and advances via the shared exitpoint.
No provider job or input file is created. First-stage memory retrieval is not
implemented; using this action as stage zero fails explicitly.

## OpenAI-compatible chat codec

`codecs.openai_chat.OpenAIChatBatchCodec[KeyT]` implements `BatchLineCodec` for
the [Chat Completions batch format](https://developers.openai.com/api/docs/guides/batch).
Construct it with `TypeAdapter(TranslationDataKey)` for translation components,
or another Pydantic key adapter for other request keys. The key is serialized as
JSON inside `custom_id`; decoding needs no in-memory request mapping.
The OpenRouter model uses a compact `uuidhex_data_type` string (for example,
`22bca258bac44fc48cc3da3999fbaa69_memories`) to fit providers' 64-character
ID limit and `[a-z0-9_-]` character restriction. Its decoder also accepts the
older JSON object and array representations; prepared files with those IDs
must be regenerated before submitting them to providers with these restrictions.

The codec emits one UTF-8 JSONL request for `/v1/chat/completions` and reads one
complete result line. It handles batch errors, HTTP/API errors, and refusals.
Non-`stop` completions (including truncation) return item failures; malformed
records raise `ValueError`. Successful results retain text and finish reason.

`max_output_tokens` maps to `max_completion_tokens` by default. Set
`max_tokens_field="max_tokens"` for compatible backends that require that field.
Model capabilities, provider limits, transport, and registry lookup remain outside
this codec. It does not implement the Responses API.

## Codec selection

`ModelName` currently supports `qwen-plus` and `qwen-flash`, both listed in
[Model Studio's batch documentation](https://www.alibabacloud.com/help/en/model-studio/batch-inference).
`TranslateConfig.model` validates this selection before job creation.

`codecs.registry.MODEL_CODECS` maps those model names directly to factories for
`OpenAIChatBatchCodec[TranslationDataKey]`, configured to use `max_tokens`.
`get_codec(model)` creates a fresh instance. No codec-name indirection or
environment mapping is needed. To add a model, extend `ModelName` and this mapping.
Preparation resolves the codec at execution time; transport uses a separate
injected client factory for the same model.
