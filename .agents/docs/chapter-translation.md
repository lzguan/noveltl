# Chapter-translation pipeline

Code checked 2026-12-03. This is the batch chapter-translation subsystem, distinct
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
| Reading previous stage, building outputs, staging, storing files | [actions/common/](../../editor-backend/src/translations/actions/common/) |
| Action modules (`load_inputs`, `filter_memories`, `prune_memories`, `translate`) | [actions/](../../editor-backend/src/translations/actions/) |
| Action discovery and form metadata | [metadata.py](../../editor-backend/src/translations/metadata.py) |
| Job/stage/batch/task & staged output/accept models | [models.py](../../editor-backend/src/translations/models.py), [tasks/jobs.py](../../editor-backend/src/translations/tasks/jobs.py) |
| Controls, dispatch reporting, output preview/accept | [service.py](../../editor-backend/src/translations/service.py), [outputs.py](../../editor-backend/src/translations/outputs.py), [router.py](../../editor-backend/src/translations/router.py) |
| Worker callback contract, step specs, wrappers, runner | [actions.py](../../editor-backend/src/translations/actions/actions.py), [execution/](../../editor-backend/src/translations/actions/execution/), [runner.py](../../editor-backend/src/translations/actions/execution/runner.py) |
| Lease ownership | [claims.py](../../editor-backend/src/translations/tasks/claims.py) |
| Normalized data, JSONL, output completeness | [records.py](../../editor-backend/src/translations/records.py), [jsonl.py](../../editor-backend/src/translations/jsonl.py), [validation.py](../../editor-backend/src/translations/validation.py) |
| Provider transport and response codecs | [clients/](../../editor-backend/src/translations/clients/), [codecs/](../../editor-backend/src/translations/codecs/) |
| Frontend pipeline builder, results viewer, review/accept | [translations panel](../../editor-frontend/src/edit/panels/translations/), [TranslationReviewPanel.tsx](../../editor-frontend/src/edit/panels/translations/TranslationReviewPanel.tsx) |

## API and worker sessions

The API and worker use `AsyncSession` throughout; `create_job` is async and
commits the caller's session. Controls commit before awaiting dispatch.

Step bodies are async: `ActionTaskContext.db` is an `AsyncSession`, callbacks
return `Awaitable[None]` (polls `Awaitable[bool]`). Inputs, outputs, validation,
and memory selection are async-generator pipelines (`src/lib/aiter.py`).
`iter_batch_memories` streams with `db.stream(...)`; nothing else may query that
session until the stream closes. Batch clients are async and open their HTTP
client per operation. OpenRouter streams its upload body; Qwen spools it to a
temp file first (the SDK reads files synchronously).

Connections and leases: the runner loads the task, commits to release the
connection (`expire_on_commit=False`), runs the step, then runs `finish_claim`
and commits. Read helpers commit after reading and before slow I/O (`_stage`,
`stage_types`, `batch_chapter_ids`, `resolve_inputs`, `get_file` before
`fetch_file`, `store_lines` before upload). `store_lines`
([files.py](../../editor-backend/src/translations/actions/common/files.py)) commits
`insert_file` immediately after upload (before `finish_claim`), `runner.py`
calls `session.expunge(task)`, and `finish_claim`
([claims.py](../../editor-backend/src/translations/tasks/claims.py)) writes the staged
task fields via one guarded Core `UPDATE`. `@stage_chapter_outputs`
([staging.py](../../editor-backend/src/translations/actions/common/staging.py)) runs
inside `translate.finalize` so staged output upserts land behind `finish_claim`'s
fence. There is no mid-step lease renewal: a step must finish within its 300 s
lease or it fails at the fence.

Steps run on taskiq ([broker.py](../../editor-backend/src/translations/broker.py),
[taskiq_actions.py](../../editor-backend/src/translations/actions/execution/taskiq_actions.py)):
queue `translations` on `EDITOR_TRANSLATIONS_DATABASE`, messages carry the task
ID as a string, one worker process with `--max-async-tasks 16` on a pooled
engine of 16+16 connections. Pending polls go through `schedule_by_time` into a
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
| `filter_memories` | `chapter`, `memories` | `memories` | Deterministic single-step filter (`READY → FINALIZING → COMPLETE`) using [marks.py](../../editor-backend/src/memory/plugins/glossary/marks.py); queries `TranslationJobChapter` / `GlossaryAssociation` / `GlossaryTerm` when `event_lookback_chapters` or `only_mentioned_terms` is enabled |
| `prune_memories` | `chapter`, `memories` | `memories` | LLM batch index-selection pruner |
| `translate` | `chapter`; optional `memories`, `terms`, `conventions` | `chapter` | LLM batch translator; `finalize` stages outputs into `TranslationChapterOutput` |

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
completeness is checked at the end. `store_lines` is the single spool-and-upload
path.

- `TermsRecord` holds an exact source-form → translation map; `ConventionsRecord`
  holds category/title/rule/rationale entries. `TermsInput` and
  `ConventionsInput` each select a memory group independently (checked for novel
  ownership). The loader snapshots pending/approved term mappings (excluding
  rejected source terms, filtered by exact substring match per pinned chapter)
  and pending/approved conventions repeated per chapter; empty results still
  produce records.
- Translation consumes `terms` and `conventions` in dedicated prompt sections;
  both pass through `filter_memories`, `prune_memories`, and `translate`
  unchanged. Tests verify delivery and preservation, not live model adherence.

## Output staging and accept workflow

- `ChapterRecord` carries an optional `title` loaded from `Chapter.chapter_title`
  in `iter_initial_records` (and matched by `TermsInput` / `filter_memories`).
  When `title` is non-empty, `translate.prepare` instructs the model to emit
  `<title>...</title>` on the first line followed by a blank line and body;
  `translate.finalize` parses `<title>...</title>` into `ChapterRecord.title`
  (clamped to `MAX_CHAPTER_TITLE_LEN`, falling back to `None` if omitted).
- `translate.finalize` is decorated with `@stage_chapter_outputs`
  ([staging.py](../../editor-backend/src/translations/actions/common/staging.py)),
  upserting translated chapter title and text into `TranslationChapterOutput`
  ([models.py](../../editor-backend/src/translations/models.py)) inside the guarded
  completion transaction.
- Preview and DB-side accept live in [outputs.py](../../editor-backend/src/translations/outputs.py)
  and [router.py](../../editor-backend/src/translations/router.py) (applying
  `coalesce(translated_title, src_chapter.chapter_title)` on create, updating
  existing target chapter titles on `overwrite` when `translated_title` is non-null,
  and recording `TranslationChapterAccept` audit rows) and are surfaced in
  [TranslationReviewPanel.tsx](../../editor-frontend/src/edit/panels/translations/TranslationReviewPanel.tsx).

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

[Pruning selections](../../editor-backend/src/translations/actions/common/memory_selections.py)
are strict integer indices into the previous stage's candidates (re-read in
`finalize`). Duplicate/out-of-range indices and unmatched records fail; output
retains original candidate order.

## Lifecycle and recovery

Each action module exports a `STEPS` tuple of `StepSpec`/`PollSpec` registered
with `register_steps`. Task names live in `task_names.py` (keep them stable;
queued messages reference them). `run_claimed_step` and `ready_next_task` take a
session factory and contain no dispatch.

- [async_actions.py](../../editor-backend/src/translations/actions/execution/async_actions.py)
  (unaudited, for local eval use) runs a batch's stages in-process behind a
  shared semaphore, bypassing `control_translation_job`.
- Model `qwen-flash-sync` uses
  [sync_client.py](../../editor-backend/src/translations/clients/sync_client.py) behind
  `BatchJobClient`: sends up to 4 concurrent `AsyncOpenAI` chat-completions
  calls inside `submit` (must fit the 300 s lease; use small batches) and writes
  results to `translations/sync-batches/<uuid>.jsonl` (no `StoredFile` row, not
  cleaned up) so the first poll completes immediately.
- Wrappers own status, failure, claim fields, and the final commit. Failure sets
  `failed_at`/`error` while keeping the lifecycle status so restart dispatch
  resumes the right step. Cancellation revokes claims and marks all unfinished
  scoped tasks, including future stages.

## Known limitations and follow-ups

### Source typo resilience in term and memory matching

- **Current behavior:** Both `TermsInput` loading ([inputs.py](../../editor-backend/src/translations/actions/common/inputs.py)) and `filter_memories` mention filtering (`_term_mentioned` in [filter_memories.py](../../editor-backend/src/translations/actions/filter_memories.py)) run in Python once per batch and use exact substring matching (`term in chapter_text`, plus bracket-mark stripping in `_term_mentioned`). [translate.py](../../editor-backend/src/translations/actions/translate.py) also instructs the model to use supplied term translations *"for exact source forms"*.
- **Observed failure mode:** Chapters with author/IME homophone variants or OCR glyph errors miss exact matching when the canonical form does not appear elsewhere in the chapter (observed on local `hermit` / `关于隐者的无尽传说` ch 537: `柯赛特` appeared 4× with zero canonical `珂赛特`, dropping the canonical translation and glossary memories so the translator invented `Kosei`; OCR variants `舌妮薇尔`/`直妮薇尔` for `古妮薇尔` only survived because `古妮薇尔` also appeared correctly, while OCR `照狱` leaked into a mentorship memory).
- **Proposed follow-up directions (unimplemented):**
  1. **Shared Chinese-aware fuzzy matcher in Python:** Exact match first; for unmatched terms ($L \ge 2$), build a per-chapter character-position inverted index and use pigeonhole candidate filtering (skip terms with $\ge 2$ missing characters; check only windows anchored on the 2 rarest term characters) scored by weighted Hamming distance with `cost(a, b) = min(phonetic_dist(a, b), visual_dist(a, b))` (using `min` so pure IME homophones and pure OCR lookalikes both score low without penalizing each other; e.g. `pypinyin` + a static `形近字` confusion table). Pure Python is sufficient at ~1k terms × ~3k chars per chapter.
  2. **Continuity/memory term union:** Also include canonical term translations for glossary terms referenced in the chapter's selected memories / continuity handoff summary, covering multi-character or all-character typos for recurring scene characters.
  3. **Prompt adjustment:** Relax the `"for exact source forms"` wording in [translate.py](../../editor-backend/src/translations/actions/translate.py) so the model applies supplied canonical translations to obvious OCR/character typos of those terms.

### Cleanup note

- `iter_initial_records` currently lives in [inputs.py](../../editor-backend/src/translations/actions/common/inputs.py) alongside shared stage helpers even though [load_inputs.py](../../editor-backend/src/translations/actions/load_inputs.py) is its sole caller; candidate to move into `load_inputs.py` in a future cleanup.

Tests: [control](../../editor-backend/tests/translations/test_controls.py),
[claim](../../editor-backend/tests/translations/test_claims.py),
[validation](../../editor-backend/tests/translations/test_validation.py),
[filter_memories](../../editor-backend/tests/translations/test_filter_memories.py),
[source deletion](../../editor-backend/tests/translations/test_source_deletion.py), and
[tests/translations](../../editor-backend/tests/translations/).
