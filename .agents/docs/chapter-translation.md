# Chapter-translation pipeline

Code checked 2027-01-02. This is the batch chapter-translation subsystem, distinct
from the memory recording and glossary [term-naming jobs](memory-jobs.md).
Term translations and conventions can be loaded as artifact streams and consumed
as optional context by translation prompts.

## Entry points

| Responsibility | Source |
| --- | --- |
| Signature type, type inference, lifecycle states | [types.py](../../editor-backend/src/translations/types.py) |
| Typed stage configs, signatures, input sources | [actions/configs.py](../../editor-backend/src/translations/actions/configs.py) (re-exported by [schemas.py](../../editor-backend/src/translations/schemas.py)) |
| Public job/stage/task envelopes | [schemas.py](../../editor-backend/src/translations/schemas.py) |
| Provider settings (`QwenSettings`, `OpenRouterSettings`) | [config.py](../../editor-backend/src/translations/config.py) |
| Reading previous stage, building outputs, staging, storing files, batch attempt lifecycle | [actions/common/](../../editor-backend/src/translations/actions/common/) (`batch_attempts.py`, `batch_collect.py`, `batch_finalize.py`, `batch_recovery.py`) |
| Action modules (`load_inputs`, `filter_memories`, `prune_memories`, `translate`) | [actions/](../../editor-backend/src/translations/actions/) |
| Action discovery, `FormSpec` builders, and pipeline check | [metadata.py](../../editor-backend/src/translations/metadata.py), [ui_config.py](../../editor-backend/src/translations/ui_config.py), [config_forms/spec.py](../../editor-backend/src/config_forms/spec.py) |
| Job/stage/batch/task, attempt history & staged output/accept models | [models.py](../../editor-backend/src/translations/models.py), [tasks/jobs.py](../../editor-backend/src/translations/tasks/jobs.py) |
| Controls, retry planning/execution, dispatch reporting, shared read queries, output preview/accept | [service.py](../../editor-backend/src/translations/service.py), [tasks/retry.py](../../editor-backend/src/translations/tasks/retry.py), [queries.py](../../editor-backend/src/translations/queries.py), [viewer.py](../../editor-backend/src/translations/viewer.py), [outputs.py](../../editor-backend/src/translations/outputs.py), [router.py](../../editor-backend/src/translations/router.py) |
| Worker callback contract, step specs, wrappers, runner | [actions.py](../../editor-backend/src/translations/actions/actions.py), [execution/](../../editor-backend/src/translations/actions/execution/), [runner.py](../../editor-backend/src/translations/actions/execution/runner.py) |
| Lease ownership | [claims.py](../../editor-backend/src/translations/tasks/claims.py) |
| Normalized data, JSONL, output completeness | [records.py](../../editor-backend/src/translations/records.py), [jsonl.py](../../editor-backend/src/translations/jsonl.py), [validation.py](../../editor-backend/src/translations/validation.py) |
| Provider transport and response codecs | [clients/](../../editor-backend/src/translations/clients/), [codecs/](../../editor-backend/src/translations/codecs/) |
| Frontend pipeline builder, results viewer, failure inspector, review/accept | [translations panel](../../editor-frontend/src/edit/panels/translations/), [TaskFailureInspector.tsx](../../editor-frontend/src/edit/panels/translations/TaskFailureInspector.tsx), [TranslationReviewPanel.tsx](../../editor-frontend/src/edit/panels/translations/TranslationReviewPanel.tsx) |

## API and worker sessions

The API and worker use `AsyncSession` throughout; `create_job` is async and
commits the caller's session. Controls commit before awaiting dispatch.

Step bodies are async: `ActionTaskContext.db` is an `AsyncSession`, callbacks
return `Awaitable[None | StepSoftFail]` (polls `Awaitable[bool]`). Inputs, outputs, validation,
and memory selection are async-generator pipelines (`src/lib/aiter.py`).
`fetch_batch_memory_rows` ([memory_inputs.py](../../editor-backend/src/translations/actions/common/memory_inputs.py))
fetches distinct memories active anywhere in the batch's chapter range once (no
`batch_size × memories` SQL join or `db.stream(...)` cursor), and
`iter_initial_records` commits after each DB read before yielding or matching
terms in Python. Batch clients are async and open their HTTP client per
operation. OpenRouter streams its upload body; Qwen spools it to a temp file
first (the SDK reads files synchronously).

Connections and leases: the runner loads the task's 4 scalar columns (`task_id`,
`stage_id`, `batch_id`, `output_file_id`) into a frozen `TaskSnapshot`
([actions.py](../../editor-backend/src/translations/actions/actions.py)),
commits to release the connection, runs the step, then runs `finish_claim` (or
`soft_fail_claim` when a step returns `StepSoftFail`) and commits. Read helpers
commit after reading and before slow I/O (`_stage`, `stage_types`,
`batch_chapter_ids`, `resolve_inputs`, `get_file` before `fetch_file`,
`load_latest_attempt`, `load_task_attempts_with_outputs`, `store_lines` before
upload). `store_lines`
([files.py](../../editor-backend/src/translations/actions/common/files.py)) commits
`insert_file` immediately after upload (before `finish_claim`). Steps write task
updates (`output_file_id`) via `write_task_update`
([task_updates.py](../../editor-backend/src/translations/actions/common/task_updates.py))
and attempt updates (`TranslationTaskAttempt`) as uncommitted Core `INSERT`/
`UPDATE`s on `context.db`; `translate.finalize` calls `stage_chapter_records`
([staging.py](../../editor-backend/src/translations/actions/common/staging.py))
on `FinalizeBatchResult.records` in that same uncommitted transaction so staged
output upserts and task/attempt updates land atomically behind `finish_claim`'s
or `soft_fail_claim`'s ([claims.py](../../editor-backend/src/translations/tasks/claims.py))
lease fence. `runner.py:run_claimed_step` wraps each step callback in
`run_with_heartbeat` ([heartbeat.py](../../editor-backend/src/jobs/heartbeat.py))
to renew `claim_expires_at` every `duration / 3` (`renew_claim`), cancelling the
in-flight step with `TranslationClaimLostError` if the claim is lost or revoked.

Steps run on taskiq ([broker.py](../../editor-backend/src/translations/broker.py),
[taskiq_actions.py](../../editor-backend/src/translations/actions/execution/taskiq_actions.py)):
queue `translations` on `EDITOR_TRANSLATIONS_DATABASE`, messages carry the task
ID as a string, one worker process with `--max-async-tasks 16` on a pooled
engine of 16+8 connections. Pending polls go through `schedule_by_time` into a
`ListRedisScheduleSource` (prefix `translations-schedules`), delivered by
`translations-scheduler` (`taskiq scheduler --update-interval 5`, run exactly
one; every reload rereads past minute buckets). Never send a poll early: the
claim gate drops it and the chain ends.

Tests patch `kiq` / `schedule_by_time` on `test_support/steps.py`'s
`step_task(name)` and run a step's body in place with `run_step(name)`.

## Streams, signatures, and full-state artifacts

A job's data flows as named **streams**, each with a `StreamType` (`chapter`,
`memories`, `terms`, `conventions`). Currently a loaded stream must be named
after its type (one stream per type; the name/type split exists for future
multi-stream pipelines).

Job creation inserts a `load_inputs` stage at `stage_num` 0; user stages start
at 1. The request's top-level `inputs` map is stored only in `LoadInputsConfig`;
`chapter` is always loaded. Each stage config model in `actions/configs.py`
exposes `signature()` → `ActionSignature` (required `inputs`, `optional_inputs`,
`outputs`, `drops`). `stage_config(action, config)` parses a stored stage row
into its typed config. Untouched streams pass through unchanged.

| Action | Inputs | Outputs | Notes |
| --- | --- | --- | --- |
| `load_inputs` | none | `chapter` + declared streams | Snapshots pinned chapters, memories, terms, conventions from Postgres |
| `filter_memories` | `chapter`, `memories` | `memories` | Deterministic single-step filter (`READY → FINALIZING → COMPLETE`) using [marks.py](../../editor-backend/src/memory/plugins/glossary/marks.py); drops unlinked glossary memories and enforces `require_all_relation_terms` on non-alias relations when `only_mentioned_terms=True` (`definitions` excluded from default categories); queries `TranslationJobChapter` / `GlossaryAssociation` / `GlossaryTerm` when `event_lookback_chapters` or `only_mentioned_terms` is enabled |
| `prune_memories` | `chapter`, `memories` | `memories` | LLM batch index-selection pruner (uses JSON + `index` via `format_memories`) |
| `translate` | `chapter`; optional `memories`, `terms`, `conventions` | `chapter` | LLM batch translator (compact bullet memories via `format_memories_for_translation`, chapter-scaled auto `max_output_tokens` in `2048..16384`, auto `presence_penalty=0.2` for Qwen models when unset); `finalize` stages outputs into `TranslationChapterOutput` |

`trace_pipeline` in [types.py](../../editor-backend/src/translations/types.py) is the
single statement of the type rules (`linked`, `broken`, `incompatible`,
`absent`). `infer_pipeline` enforces it at creation (`TranslationJobCreate.validate_pipeline`)
and at runtime (`stage_types` in `actions/common/inputs.py`). `check_pipeline`
in [metadata.py](../../editor-backend/src/translations/metadata.py) backs
`POST /translation-jobs/check` for the frontend lane diagram
([pipeline-diagram/](../../editor-frontend/src/edit/panels/translations/pipeline-diagram/));
layout and port compatibility come strictly from the backend response. Stage
numbers in errors and `source` indices are stored numbers (user's first stage is
`1`).

**Every task's output file is the full state after its stage.** A stage reads
the previous stage's file (`resolve_inputs`), filters to declared inputs
(`select_streams`, `group_by_chapter`), and writes untouched streams plus its
own (`output_records`), validated by `validate_output_records` (logical key
`(chapter_id, stream)`). **Exhaust the iterator before publishing**;
completeness is checked at the end. [files.py](../../editor-backend/src/translations/actions/common/files.py)
owns both sides of artifact compression: `store_lines` streams JSONL through
gzip directly into `upload_file(..., content_encoding="gzip")` (no temp file),
and `fetch_stored_file` transparently decompresses `"gzip"` while passing
legacy uncompressed (`content_encoding=None`) artifacts through unchanged.

- `TermsRecord` holds an exact source-form → translation map; `ConventionsRecord`
  holds category/title/rule/rationale entries. `TermsInput` and
  `ConventionsInput` each select a memory group independently (checked for novel
  ownership). The loader snapshots pending/approved term mappings (excluding
  rejected source terms, filtered by exact substring match per pinned chapter
  plus bounded transitive expansion across active pairwise `ALIAS_MARKS`
  relations in [term_inputs.py](../../editor-backend/src/translations/actions/common/term_inputs.py))
  and pending/approved conventions repeated per chapter; empty results still
  produce records. `filter_memories._load_glossary_term_links` queries
  `GlossaryAssociation` scoped strictly to the batch's candidate glossary
  `memory_id`s (skipping the query when empty).
- Translation consumes `terms` (`format_terms_for_translation`, `source -> target`
  lines) and `conventions` (`format_conventions_for_translation`,
  `- [category] title: rule` bullets omitting `rationale`) in dedicated prompt
  sections alongside structured system-prompt guardrails (data boundary,
  pronoun/POV consistency, and short/substring glossary rules); both streams pass
  through `filter_memories`, `prune_memories`, and `translate` unchanged.
  `translate._build_chapter_record` falls back to matching an unclosed
  single-line `<title>...\n\n` header when `</title>` is omitted.
  [text_patterns.py](../../editor-backend/src/translations/text_patterns.py)
  provides standalone literal/regex occurrence matching and preset patterns
  (`cjk_leakage`, `unparsed_tag`, `replacement_char`). Tests verify delivery and
  preservation, not live model adherence.

## Output staging and accept workflow

- `ChapterRecord` carries an optional `title` loaded from `Chapter.chapter_title`
  in `iter_initial_records` (and matched by `TermsInput` / `filter_memories`).
  When `title` is non-empty, `translate.prepare` instructs the model to emit
  `<title>...</title>` on the first line followed by a blank line and body;
  `translate.collect` parses `<title>...</title>` into `ChapterRecord.title`
  (clamped to `MAX_CHAPTER_TITLE_LEN`, falling back to `None` if omitted).
- `translate.finalize` calls `finalize_batch_attempt`
  ([batch_finalize.py](../../editor-backend/src/translations/actions/common/batch_finalize.py))
  and passes `result.records` to `stage_chapter_records`
  ([staging.py](../../editor-backend/src/translations/actions/common/staging.py)),
  upserting translated chapter title and text into `TranslationChapterOutput`
  ([models.py](../../editor-backend/src/translations/models.py)) inside the guarded
  completion or soft-fail transaction (`upsert_staged_chapter_outputs` skips no-op
  updates via `IS DISTINCT FROM` so unchanged chapters retain their original
  `updated_at` / `staged_at` across retries). On clean completion, `result.records`
  holds all merged attempts' records (committed alongside `output_file_id` and
  `finish_claim`); on partial failure, `result.records` holds the latest attempt's
  salvaged `attempt_output_file` records (committed alongside `soft_fail_claim`
  into `RECOVERING`).
- Preview, staged outputs + unstaged batch status (`GET /{jobId}/outputs?stageId=...`,
  requiring `stageId` with `TranslationReviewPanel` defaulting to the last
  `translate` stage; `stages` lists all `translate` stages including 0-count
  stages; `items` lists staged chapters and `unstaged_batches` groups unstaged
  chapters by batch with status `"failed"` / `"cancelled"` / `"processing"` /
  `"pending"`, derived purely in SQL from the earliest incomplete task up to
  `selected_stage_id`), and DB-side accept (also requiring `stage_id`) live in
  [outputs.py](../../editor-backend/src/translations/outputs.py)
  and [router.py](../../editor-backend/src/translations/router.py) (applying
  `coalesce(translated_title, src_chapter.chapter_title)` on create, updating
  existing target chapter titles on `overwrite` when `translated_title` is non-null,
  and recording `TranslationChapterAccept` audit rows) and are surfaced in
  [TranslationReviewPanel.tsx](../../editor-frontend/src/edit/panels/translations/TranslationReviewPanel.tsx),
  [UnstagedChaptersDialog.tsx](../../editor-frontend/src/edit/panels/translations/UnstagedChaptersDialog.tsx),
  and [AcceptTranslationDialog.tsx](../../editor-frontend/src/edit/panels/translations/AcceptTranslationDialog.tsx).

## Source and memory selection

Job creation pins each selected chapter's latest content ID in
`TranslationJobChapter`; later source edits do not silently replace that input.
Ranges have inclusive starts and exclusive ends. The loader captures chapters
and memories when its task first runs, not at creation; retrying the loader
re-reads the database.

[Memory retrieval](../../editor-backend/src/translations/actions/common/memory_inputs.py)
runs in the loader and uses active pending/approved memories at chapter N (`end`
is null or `> N`; `start < N` by default via `exclude_current_chapter`, else
`<= N`). Optional filters distinguish `None` (unfiltered) from `[]` (none).
`MemoryType.SUMMARY` rows are capped at `MAX_LOADED_SUMMARIES_PER_CHAPTER = 10`
both for prior-batch SQL retrieval (single `UNION ALL` query preserving
`(memory_start_num DESC, memory_id ASC)`) and per chapter in
`build_batch_memory_records`, without mutating `memories.memory_end_num`.

[Pruning selections](../../editor-backend/src/translations/actions/common/memory_selections.py)
are strict integer indices into the previous stage's candidates (re-read in
`collect`). Duplicate/out-of-range indices and unmatched records fail; output
retains original candidate order.

## Lifecycle, state machine, and partial-batch recovery

Each action module exports a `STEPS` tuple of `StepSpec` / `PollSpec` / `FinalStepSpec`
([actions.py](../../editor-backend/src/translations/actions/actions.py)) registered with
`register_steps(callbacks, STEPS, retry_planner=...)`. Transitions are explicit via
`step_name` and `next_step` (never implicit index order); `FinalStepSpec` finishes at
`COMPLETE` and triggers `ready_next_task`. Task names live in
[task_names.py](../../editor-backend/src/translations/task_names.py) (keep them stable;
queued messages reference them). `run_claimed_step` and `ready_next_task` in
[runner.py](../../editor-backend/src/translations/actions/execution/runner.py) take a
session factory and contain no dispatch.

- **Control boundaries:**
  - `start` and `resume` use `_start_or_resume_statement` in
    [service.py](../../editor-backend/src/translations/service.py) to dispatch runnable/expired
    tasks without altering failed-batch recovery state.
  - `retry` delegates to `retry_failed_tasks` in
    [tasks/retry.py](../../editor-backend/src/translations/tasks/retry.py), scoped strictly to
    batches with at least one failed/cancelled task and no live claim (matching
    `viewer.py:retryable_batches`). For each eligible batch, it calls the action's registered
    `RetryPlanner` (`plan_retry`) on the earliest incomplete stage, clears `failed_at`/`error`
    on any later failed tasks in that batch, and returns `RetryDispatch` items.
- **Batch action state machine (`translate` and `prune_memories`):**
  - Normal path: `READY → PREPARING (prepare) → PREPARED → SUBMITTING (submit) → PROCESSING (poll) → PROCESSED → COLLECTING (collect) → COLLECTED → FINALIZING (finalize) → COMPLETE`.
  - Soft-fail & recovery path: `FINALIZING (finalize)` returns `StepSoftFail` → `soft_fail_claim` marks `status = RECOVERING` with `failed_at`/`error` (without advancing `next_step` or raising) → user clicks Retry → `RECOVERING (recover) → PREPARED → SUBMITTING (submit) → ...`.
  - `StepSpec` / `FinalStepSpec` declare an optional `soft_fail: NonCompleteTaskStatus | None` target (validated at `register_steps` to match a registered step's `expect` state). `runner.py:run_claimed_step` joins `TranslationStage` on its initial task load, wraps execution in a `translation.step` span ([logging_config.py](../../editor-backend/src/logging_config.py)), and commits uncommitted DB writes behind `finish_claim` (`"advanced"`) or `soft_fail_claim` (`"soft_failed"`). Plain exceptions fail the claim in place (`fail_claim`) without changing lifecycle status.
  - `plan_batch_retry` ([batch_recovery.py](../../editor-backend/src/translations/actions/common/batch_recovery.py)): pure `match task.status` with no `CANCELLED_ERROR` branching:
    - `WAITING`/`READY`/`PREPARING` → `READY` (`clear_output_file=True`).
    - `PREPARED`/`SUBMITTING` → `PREPARED`.
    - `PROCESSING` → `PROCESSING`.
    - `PROCESSED`/`COLLECTING` → `PROCESSED`.
    - `COLLECTED`/`FINALIZING` → `COLLECTED`.
    - `RECOVERING` → `RECOVERING`.
  - `translation_tasks.status` is `VARCHAR(16)` (widened from `VARCHAR(10)` alongside `translation_task_attempts` in migration `cf605f8418b5` so `"collecting"` fits).
- **Per-attempt tracking (`translation_task_attempts`) and step ownership:**
  - `translation_task_attempts` (`TranslationTaskAttempt` in [models.py](../../editor-backend/src/translations/models.py)) owns all per-attempt batch state (`UNIQUE(task_id, attempt_num)`, `attempt_num >= 1`, `ON DELETE CASCADE` on `task_id`): `request_file_id`, `provider_batch_id`, `provider_output_id`, `provider_batch_error`, `attempt_output_file_id`, `error_file_id`, and `error`. `TranslationTask` holds only orchestration state (`status`, `output_file_id`, `failed_at`, `error`, `next_poll_at`, claim fields).
  - Single-writer progression across steps:
    - **`prepare` / `recover` (`batch_attempts.py:create_batch_attempt`, `batch_recovery.py`):** inserts attempt `N` with `request_file_id` (single `INSERT ... SELECT coalesce(max(attempt_num), 0) + 1 ... RETURNING`). `recover_batch_attempt` is 100% local (zero provider calls), reading prior attempts' `attempt_output_file`s from object storage to rebuild requests for only missing chapters.
    - **`submit` (`batch_attempts.py:submit_batch_attempt`):** loads latest attempt's `request_file_id`, calls `client.create_batch_job`, writes `provider_batch_id`.
    - **`poll` (`batch_attempts.py:poll_batch_attempt`):** status-only check via `client.poll_batch_job`. On `BatchJobComplete`, writes `provider_output_id` and returns `True`; on `BatchJobFailed`, writes `provider_batch_error` and returns `True` (so `PROCESSING → PROCESSED` advances into `collect` for error-file decoding); never downloads files.
    - **`collect` (`batch_collect.py:collect_batch_attempt`):** sole owner of `client.fetch_batch_output`, `client.fetch_batch_errors`, response/error decoding (`BatchLineCodec.decode_errors`), and `BatchOutputNotFoundError` handling. Writes `attempt_output_file_id`, `error_file_id`, and `error` on the latest attempt:
      - If `provider_output_id is None` (failed provider batch): pulls `fetch_batch_errors`, writes `error_file_id` + summary `error`, leaves `attempt_output_file_id=None`.
      - If all expected chapters decode cleanly with zero errors: writes `attempt_output_file_id` and leaves `error_file_id=None`, `error=None`.
      - If any per-line error, missing chapter, or `BatchOutputNotFoundError` occurs: pulls `fetch_batch_errors`, skips redundant `"missing"` rows for chapters explained by `provider_error`, invalidates only the duplicated chapter on same-attempt duplicate lines (salvaging the other clean chapters), stores salvaged records (`attempt_output_file_id`, omitted if `remaining_ids` is empty so retries never collide) + combined JSONL `error_file_id` + summary `error`.
      - Transient transport/S3 errors propagate uncaught so retrying `COLLECTING` re-runs `collect` in place without re-billing.
    - **`finalize` (`batch_finalize.py:finalize_batch_attempt`):** 100% local (zero provider calls). If `latest.error` or `latest.error_file_id` is set, loads `latest.attempt_output_file` (if any) and returns `FinalizeBatchResult(soft_fail=StepSoftFail(...), records=...)`; otherwise merges all attempts' `attempt_output_file` records through `output_records`, uploads `output_file_id`, writes `TranslationTask.output_file_id`, and returns `FinalizeBatchResult(soft_fail=None, records=produced_records)`.
  - **Failure inspector API:** `GET /translation-jobs/{jobId}/tasks/{taskId}/failures` ([viewer.py](../../editor-backend/src/translations/viewer.py), [router.py](../../editor-backend/src/translations/router.py)) queries `TranslationTaskAttempt` rows where `error IS NOT NULL OR error_file_id IS NOT NULL` (mapping `attempt_id → failure_id` for API compatibility), streams `error_file_id` / `attempt_output_file_id` after releasing the DB session (mapping `chapter_id → chapter_num` via `TranslationJobChapter`, returning no full prompt/output text), consumed lazily by [TaskFailureInspector.tsx](../../editor-frontend/src/edit/panels/translations/TaskFailureInspector.tsx) and [UnstagedChaptersDialog.tsx](../../editor-frontend/src/edit/panels/translations/UnstagedChaptersDialog.tsx).
- [async_actions.py](../../editor-backend/src/translations/actions/execution/async_actions.py)
  (unaudited, for local eval use) runs a batch's stages in-process behind a
  shared semaphore, bypassing `control_translation_job`.
- `QwenClient` ([qwen_client.py](../../editor-backend/src/translations/clients/qwen_client.py))
  gates `create_batch_job` behind an owned `asyncio.Semaphore`
  (`QWEN_SUBMIT_MAX_CONCURRENCY`, default `4`) and retries transient upload /
  batch-creation errors (`APIConnectionError`, `408`/`409`/`429`/`5xx`, up to
  `QWEN_SUBMIT_MAX_RETRIES`, default `4`, rewinding the temporary spool file
  before each `files.create` retry and honoring `Retry-After` / `Retry-After-Ms`
  capped at `30s`) while failing immediately on permanent `4xx` errors.
- Models `qwen3.5-plus` (`enable_thinking=False`) and `qwen-flash-sync` use
  [sync_client.py](../../editor-backend/src/translations/clients/sync_client.py) behind
  `BatchJobClient`: shares an owned `asyncio.Semaphore` across worker tasks
  (`QWEN_SYNC_MAX_CONCURRENCY`, default `16`) for concurrent `AsyncOpenAI`
  chat-completions calls inside `submit` (forwarding non-standard codec body
  fields via `extra_body`; lease renewed mid-step by `run_with_heartbeat`) and
  writes results to `translations/sync-batches/<uuid>.jsonl` (no `StoredFile`
  row, not cleaned up) so the first poll completes immediately.
- Wrappers own status, failure, claim fields, and the final commit. Failure sets
  `failed_at`/`error` while keeping the lifecycle status so restart dispatch
  resumes the right step. Cancellation revokes claims and marks all unfinished
  scoped tasks, including future stages.

## Known limitations and follow-ups

### Deferred pipeline & recovery follow-ups (unimplemented proposals)

- **Cascading partial stage handoffs (Step 2 follow-up):** Partial failures on `translate` now immediately stage salvaged chapters into `TranslationChapterOutput` for preview/accept, while `output_file_id` and inter-stage handoffs (`ready_next_task`, `resolve_inputs`, `validate_output_records`) remain strictly all-or-nothing until the whole batch succeeds. Allowing partial `output_file_id` to advance downstream stages (`prune_memories → translate` or chained `translate → translate`) is deferred to a follow-up.

### Source typo resilience in term and memory matching

- **Current behavior:** Both `TermsInput` loading ([inputs.py](../../editor-backend/src/translations/actions/common/inputs.py), expanding active pairwise `ALIAS_MARKS` links via [term_inputs.py](../../editor-backend/src/translations/actions/common/term_inputs.py)) and `filter_memories` mention filtering (`_term_mentioned` in [filter_memories.py](../../editor-backend/src/translations/actions/filter_memories.py)) run in Python once per batch and use exact substring matching (`term in chapter_text`, plus bracket-mark stripping in `_term_mentioned`) to seed matched terms.
- **Observed failure mode:** Chapters with author/IME homophone variants or OCR glyph errors miss exact matching when the canonical form does not appear elsewhere in the chapter (observed on local `hermit` / `关于隐者的无尽传说` ch 537: `柯赛特` appeared 4× with zero canonical `珂赛特`, dropping the canonical translation and glossary memories so the translator invented `Kosei`; OCR variants `舌妮薇尔`/`直妮薇尔` for `古妮薇尔` only survived because `古妮薇尔` also appeared correctly, while OCR `照狱` leaked into a mentorship memory).
- **Proposed follow-up directions (unimplemented):**
  1. **Shared Chinese-aware fuzzy matcher in Python:** Exact match first; for unmatched terms ($L \ge 2$), build a per-chapter character-position inverted index and use pigeonhole candidate filtering (skip terms with $\ge 2$ missing characters; check only windows anchored on the 2 rarest term characters) scored by weighted Hamming distance with `cost(a, b) = min(phonetic_dist(a, b), visual_dist(a, b))` (using `min` so pure IME homophones and pure OCR lookalikes both score low without penalizing each other; e.g. `pypinyin` + a static `形近字` confusion table). Pure Python is sufficient at ~1k terms × ~3k chars per chapter.
  2. **Continuity/memory term union:** Also include canonical term translations for glossary terms referenced in the chapter's selected memories / continuity handoff summary, covering multi-character or all-character typos for recurring scene characters.
  3. **Prompt adjustment:** Relax the `"for exact source forms"` wording in [translate.py](../../editor-backend/src/translations/actions/translate.py) so the model applies supplied canonical translations to obvious OCR/character typos of those terms.

### Cleanup note

- `iter_initial_records` currently lives in [inputs.py](../../editor-backend/src/translations/actions/common/inputs.py) alongside shared stage helpers even though [load_inputs.py](../../editor-backend/src/translations/actions/load_inputs.py) is its sole caller; candidate to move into `load_inputs.py` in a future cleanup.

Tests: [control](../../editor-backend/tests/translations/test_controls.py),
[recovery](../../editor-backend/tests/translations/test_recovery.py),
[claim](../../editor-backend/tests/translations/test_claims.py),
[validation](../../editor-backend/tests/translations/test_validation.py),
[filter_memories](../../editor-backend/tests/translations/test_filter_memories.py),
[source deletion](../../editor-backend/tests/translations/test_source_deletion.py), and
[tests/translations](../../editor-backend/tests/translations/).
