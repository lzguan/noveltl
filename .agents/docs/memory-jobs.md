# Memory-job implementation

Code checked 2026-12-27.

## Source map

| Responsibility | Source |
| --- | --- |
| Stored parameter versions and internal stage configs | [config.py](../../editor-backend/src/memory/agent/config.py) |
| UI `FormSpec` (`GET /memory-agent/jobs/form-spec`) & `MemoryJobUIConfig` → `JobParamsV3` adapter | [ui_config.py](../../editor-backend/src/memory/agent/ui_config.py), [config_forms/spec.py](../../editor-backend/src/config_forms/spec.py) |
| Agent provider settings (`InceptionSettings`) | [settings.py](../../editor-backend/src/memory/agent/settings.py) |
| Job/task rows & typed workspace/shadow schema | [models.py](../../editor-backend/src/memory/models.py), [shadow_models.py](../../editor-backend/src/memory/shadow_models.py) |
| Publication, cleanup, read overlay, staging | [workspaces.py](../../editor-backend/src/memory/workspaces.py), [overlay.py](../../editor-backend/src/memory/overlay.py), [staging.py](../../editor-backend/src/memory/staging.py) |
| Tool/workspace transaction helpers | [transactions.py](../../editor-backend/src/memory/agent/transactions.py) |
| Creation, claims, heartbeat, schedule, execution, retries | [tasks/jobs.py](../../editor-backend/src/memory/agent/tasks/jobs.py), [jobs/heartbeat.py](../../editor-backend/src/jobs/heartbeat.py), [tasks/schedule.py](../../editor-backend/src/memory/agent/tasks/schedule.py), [tasks/tasks.py](../../editor-backend/src/memory/agent/tasks/tasks.py) |
| Continuity summary & glossary queries/marks | [memory/access.py](../../editor-backend/src/memory/access.py), [glossary/access.py](../../editor-backend/src/memory/plugins/glossary/access.py), [glossary/marks.py](../../editor-backend/src/memory/plugins/glossary/marks.py) |
| Agent factories, model registry, thin stage runners | [agents/](../../editor-backend/src/memory/agent/agents/), [registry.py](../../editor-backend/src/memory/agent/registry.py), [stages/](../../editor-backend/src/memory/agent/stages/) |
| Access checks, dispatch, response construction | [service.py](../../editor-backend/src/memory/agent/service.py) |
| Worker entry points and result logging | [dispatch/](../../editor-backend/src/memory/agent/dispatch/) |
| Abandoned memory-job sweeper | [sweeper.py](../../editor-backend/src/memory/agent/sweeper.py), [sweeper_tasks.py](../../editor-backend/src/memory/agent/sweeper_tasks.py) |

## Configuration and task identity

`MemoryJob.job_params` stores versioned JSON as written: DB rows may hold V1
(recording only), V2 (optional per-stage fields, resolved as recording →
conventions → naming), or V3 (ordered `stages` list of `StageConfig` tagged by
`stage_name`). `resolve_stages` / `parse_job_params` upgrade any stored version
to V3 for execution and API responses.

Public HTTP creation (`POST /memory-agent/jobs`) accepts a flat `MemoryJobUIConfig`
matching the `FormSpec` served by `GET /memory-agent/jobs/form-spec`
([ui_config.py](../../editor-backend/src/memory/agent/ui_config.py)); the router
compiles it into `JobParamsV3` via `compile_memory_job_ui_config` (auto-adding
required `*_read` toolsets and ignoring disabled parent toggles) before calling
`create_job`. Internal `create_job` still accepts raw `JobParams`. Frontend form
rendering uses [useConfigForm.ts](../../editor-frontend/src/components/config-form/useConfigForm.ts)
and [ConfigFormRenderer.tsx](../../editor-frontend/src/components/config-form/ConfigFormRenderer.tsx).

Creation inserts every stage's tasks in one `INSERT .. FROM SELECT` over a
`UNION ALL`. `stage_task_chapters` in
[jobs.py](../../editor-backend/src/memory/agent/tasks/jobs.py) creates one task per
chapter, except conventions, which gets one task on the range's last chapter so
stage barriers place it after recording and before naming. Ranges are
`[start, end)`. The task PK is `(memory_job_id, chapter_id, stage_num)`; tasks
store neither a stage name nor a config, and the frontend maps `stage_num` via
`jobParams.stages[stageNum].stageName`. Execution indexes `dict[int, StageConfig]`
by `stage_num` — never key configs by stage name.

## Worker call flow and session boundaries

```text
run_memory_job()                           # taskiq entry (async)
└─ run_all_tasks(WorkerSessionLocal)       # async_sessionmaker[AsyncSession]
   └─ run_tasks()
      ├─ claim_job()                       # short session
      ├─ arun_tasks()                      # repeated per task
      │  ├─ aiterate_tasks()
      │  │  └─ claim_next_task()           # short session
      │  ├─ _run_single_task()             # retried on transient LLM errors
      │  │  ├─ fetch chapter + create workspace + commit  # short session
      │  │  └─ run_*_stage()               # one session on MemAgentDeps.db
      │  │     ├─ prepare context / decide whether to skip
      │  │     └─ agent.run() under ToolManager.parallel_execution_mode("sequential")
      │  │        └─ tools / output hooks → tool_transaction → shadow writes → commit
      │  └─ _complete_workspace_task()     # outside retry loop
      │     ├─ publish_workspace()         # dedicated autocommit connection + DO block
      │     └─ _cleanup_workspace()        # short session: delete workspace + commit
      ├─ refresh_job()                     # short session after each completed task
      └─ release_job()                     # short session in finally
```

`run_memory_task() → run_one_task() → run_tasks()` uses `claim_task()` instead
of `claim_next_task()`. Worker processes configure stdout logging in a
`TaskiqEvents.WORKER_STARTUP` hook on `make_jobs_broker()`
([jobs/broker.py](../../editor-backend/src/jobs/broker.py),
[logging_config.py](../../editor-backend/src/logging_config.py)) because Python 3.14+'s
`forkserver` start method does not inherit the parent's `basicConfig()`.
[tasks/tasks.py](../../editor-backend/src/memory/agent/tasks/tasks.py) logs job
claim and per-task start/retry/failure lines;
[log_results.py](../../editor-backend/src/memory/agent/dispatch/log_results.py)
logs compact per-task `INFO` summaries (and `output` + `usage` at `DEBUG`, with
no JSONL file sink or full `messages` dump) plus per-job totals via
`MemoryJobLogger` in `run_memory_job()`.

- **Session ownership:** Every outer lifecycle phase (claim, workspace creation,
  agent run, publication, commit verification, cleanup, failure marking, lease
  refresh/release) uses its own short-lived session from `session_factory`
  ([tasks/tasks.py](../../editor-backend/src/memory/agent/tasks/tasks.py)). Inside
  `_run_single_task`, a single `AsyncSession` backs `MemAgentDeps.db`, so the
  stage runs under `ToolManager.parallel_execution_mode("sequential")` and every
  tool/hook uses async `tool_transaction`
  ([transactions.py](../../editor-backend/src/memory/agent/transactions.py)) to commit
  completed operations (including read tools) and roll back failed attempts
  before returning to the model. Without a workspace, `tool_transaction` /
  `workspace_transaction` preserve the caller's transaction ownership.
- **Scheduling & ordering:** `TaskSchedule`
  ([schedule.py](../../editor-backend/src/memory/agent/tasks/schedule.py)) compiles
  atomic claim queries (`next_unfinished`, `unfinished_prerequisites`,
  `run_order`). All current jobs use `StageBarrierSchedule` (ordered by
  `stage_num`, then `chapter_num`; a failed task blocks later work until
  retried). Direct `run_one_task` enforces lower-stage prerequisites but not
  within-stage chapter order.
- **Transient LLM retries:** `arun_tasks` retries `_run_single_task` up to
  `DEFAULT_MAX_TASK_RETRIES` (3) on `_RETRYABLE_TASK_ERRORS` and
  `ModelHTTPError` statuses `408`/`409`/`429`/`5xx` (excluding
  `ModelRequestRejectedError` and `ModelQuotaExceededError`) with capped
  exponential backoff (2 s base, 30 s cap, honoring `retry_after`). Each failed
  attempt discards its workspace and retries in a fresh workspace;
  `before_retry=_ensure_claim_alive` refreshes the job claim before and after
  sleeping (`MemoryJobClaimLostException` is never retried). Publication
  (`_complete_workspace_task`) sits outside the retry loop.
- **Failure, claim leases, and sweeping:** `DEFAULT_CLAIM_DURATION` is 5
  minutes, renewed mid-task every `DEFAULT_HEARTBEAT_INTERVAL` (1 minute) via
  `@with_heartbeat` ([jobs/heartbeat.py](../../editor-backend/src/jobs/heartbeat.py))
  and after each completed task / around retry backoffs. If a heartbeat tick sees
  the claim lost (`refresh_job` returns `False`), it immediately cancels the
  in-flight agent task (triggering workspace cleanup) and raises
  `MemoryJobClaimLostException`. Non-retryable or exhausted errors mark the task
  failed only while the original claim is still owned. An expired/replaced claim
  cannot publish drafts or overwrite the replacement worker's task state. A minute
  sweeper on `jobs-worker`/`jobs-scheduler`
  ([sweeper.py](../../editor-backend/src/memory/agent/sweeper.py),
  [sweeper_tasks.py](../../editor-backend/src/memory/agent/sweeper_tasks.py) —
  kept free of agent SDK imports) re-enqueues expired-claim jobs with runnable
  tasks and unclaimed jobs with orphaned `PROCESSING` tasks, and clears expired
  claims on idle jobs. If a publication `COMMIT` raises ambiguously
  (`WorkspaceCommitUnknownError`), a fresh session checks persisted task status
  before treating it as failed; there is no blind retry. Crashes or cleanup
  failures can leave orphan workspaces (no periodic reaper yet).
- **Stage context:** Each stage loads the latest chapter content; no agent run
  context or source revision is persisted between stages. Agent creation happens
  per stage (naming and conventions skip agent creation when there is no work,
  still completing and cleaning up their workspace). `get_terms_in_chapter_range`
  ([glossary/access.py](../../editor-backend/src/memory/plugins/glossary/access.py))
  loads candidate terms once and streams latest chapters in `chapter_num ASC`
  order (`yield_per=50`) through `SubstringMatcher`
  ([substring_match.py](../../editor-backend/src/lib/substring_match.py), 2-char
  bigram prefilter) with early stop at `limit + 1` instead of a Cartesian SQL
  `strpos()` join (which took ~10 min on a 2,174-chapter prod novel). If
  multi-term scanning across full novels ever becomes hot again, `SubstringMatcher`
  can be swapped to a C/Rust Aho-Corasick automaton (e.g. `pyahocorasick`) without
  changing callers.

## Shadow workspaces, provenance, and publication

Workspaces reference `(memory_job_id, chapter_id, stage_num)` with typed shadow
tables for memories, terms, associations, translations, and conventions
([shadow_models.py](../../editor-backend/src/memory/shadow_models.py), squashed into the
initial Alembic migration). Published and shadow models share column-only mixins
and import `Base` from `src.model_base` (avoiding circular registration with
`src.models`).

- **Keys & tombstones:** Shadows key on `(workspace_id, entity key)` with a
  `deleted` tombstone flag (create-then-delete removes the draft instead of
  writing a tombstone). Entity/parent FKs to published tables are intentionally
  omitted because parents may exist only as drafts; group/content FKs remain.
- **Chapter provenance:** `recorded_on` (nullable FK to
  `chapter_contents.chapter_content_id`, `ON DELETE SET NULL`) is stamped from
  `MemAccessContext.chapter_content_id` on agent term creation, convention
  create/revise, and term-translation upsert (preserved across human convention
  edits; `memories.memory_observed_in` is also nullable `SET NULL`).
- **Workspace reads (`overlay.py`):** When `workspace_id` is set, `visible_rows`
  builds a `UNION ALL` of published rows without a matching shadow key and
  nondeleted shadow rows for that workspace (exclusion runs before caller
  filters so edited/deleted drafts mask published rows). `workspace_read` sets
  an ORM identity token per workspace and refreshes snapshots; materialize
  results before commit and never mutate overlay rows through the published
  mapper. Note: overlays add material query cost compared to published reads.
- **Workspace writes (`staging.py`):** Agent mutations read the visible row and
  upsert into the shadow table via `stage_record` without committing (caller
  savepoints still roll back failed tool attempts). `check_workspace` validates
  job/group/chapter; claim ownership is enforced only at publication. Human
  review accessors (`approve_*`, `reject_*`, `mark_*_pending`) remain
  published-only.
- **Publication (`workspaces.py`):** Runs on a dedicated autocommit connection
  with an explicit transaction: first conditionally updates the owned job row
  (locking it without extending expiry), then runs set-based Core DML inside
  PostgreSQL `DO` blocks asserting claim ownership, processing status, and
  `clock_timestamp()` expiry. Deletes tombstones before upserts, inserts terms
  before memories, and inserts associations/translations after parents.
  Publication is **last write wins** (every nondeleted shadow row overwrites the
  complete published row, including late human edits/reviews) and bundles task
  completion + `COMMIT` in the final request. Workspace deletion runs in a
  separate session afterward so cleanup failure cannot undo publication.

## Adding a stage or agent

Paths under `editor-backend/src/memory/agent/` unless noted:

1. [config.py](../../editor-backend/src/memory/agent/config.py): add `<X>Config`
   (`extra="forbid"`) and `<X>StageConfig` to the `StageConfig` union (do not
   extend legacy V1/V2 models).
2. `StageName` in [memory/types.py](../../editor-backend/src/memory/types.py).
3. `stage_task_chapters` case in `tasks/jobs.py` (`match` checked by pyrefly).
4. `agents/<x>.py` (using `registry.model_configuration`), `prompts/<x>.py`,
   `stages/<x>.py`.
5. `_run_single_task` branch and `CompletedMemoryTask.result` union in
   `tasks/tasks.py`.
6. Expose stage fields in [ui_config.py](../../editor-backend/src/memory/agent/ui_config.py) (`MemoryJobUIConfig`, `build_memory_job_form_spec`, `compile_memory_job_ui_config`).
7. Regenerate OpenAPI & frontend client ([verification](verification.md)).
8. Update [stages.ts](../../editor-frontend/src/memory/agent/stages.ts) and
   `toMemoryJobUIConfig` in [CreateMemoryJobForm.tsx](../../editor-frontend/src/memory/agent/components/CreateMemoryJobForm.tsx).

When stubbing inference in tests, monkeypatch `model_configuration` on the
`agents/<x>` module that imported it, not on `registry`.

## Tests

- [Config](../../editor-backend/tests/memory/test_memory_job_config.py), [jobs](../../editor-backend/tests/memory/test_memory_jobs.py), [sweeper](../../editor-backend/tests/memory/test_memory_job_sweeper.py), [tasks & retries](../../editor-backend/tests/memory/test_memory_agent_tasks.py), [worker concurrency](../../editor-backend/tests/memory/test_memory_agent_worker.py)
- [Service](../../editor-backend/tests/memory/test_memory_agent_service.py), [router](../../editor-backend/tests/memory/test_memory_agent_router.py)
- [Shadow schema](../../editor-backend/tests/memory/test_shadow_schema.py), [reads](../../editor-backend/tests/memory/test_shadow_reads.py), [writes](../../editor-backend/tests/memory/test_shadow_writes.py), [publication](../../editor-backend/tests/memory/test_workspace_publication.py), [transactions](../../editor-backend/tests/memory/test_workspace_transactions.py)
