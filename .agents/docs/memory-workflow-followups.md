# Memory workflow follow-ups

Discussed directions, not implemented behavior or an approved design. Current
behavior is in [memory jobs](memory-jobs.md),
[chapter translation](chapter-translation.md), and
[translation conventions](translation-conventions.md).

## Conventions

- **Windowed schedules:** a params option compiled into the schedule queries,
  e.g. record N chapters, conventions, name N, so conventions cadence and stage
  barriers share one mechanism. Stages already run as job-wide barriers.
- **Agent inputs:** a chapter-excerpt tool (style needs prose evidence) and
  possibly selectable toolsets; keep tools pluggable rather than growing the
  context. The job form does not set `since_chapter_num` yet.
- **Dry-run naming as input:** name first so the agent resolves observed
  rendering variance. `term_translations` records the chapter content it was
  written on (`recorded_on`, see [memory jobs](memory-jobs.md#shadow-workspaces-provenance-and-publication))
  but not the job, so keep drafts out of the table rather than persisting and
  clearing them. V3 params allow two naming stages in one job.
- Flagging existing mappings that conflict with a convention is deferred.

## Dependencies between whole jobs

No table or completion trigger exists. Keep this separate from `stage_num`
(execution order inside one job). Guarantees to design for: dependents wait for
successful completion (failure or abort does not count); duplicate completion
handling does not launch duplicate work; retries stay local to each job; cycles
are impossible. Sketch: `memory_job_dependencies(job_id, depends_on_job_id)`
written only at creation, a completion check on every task-completion path, and
a conditional update guarding dependent dispatch instead of locks.

## Story arcs

Quick-transmigration and infinite-flow novels need per-world scoping. Glossary
terms are unique per `(group, term)`, so one name in different worlds collapses
into one term. A first-class arc (e.g. nullable `arc_id`, null meaning global)
could scope terms, memories, and conventions. Chapter ranges fit contiguous
worlds but not recurring instance types. Untested workaround: a memory group per
world.

## Job ownership and agent access

Memory and translation jobs store no user; access is checked only through the
memory group when a job is created or started, so a job acts with its group's
reach rather than its creator's (revoked users' jobs still run). Unverified:
whether memory-group edit access always implies reading every chapter an agent
reads. Possible fix: nullable `created_by` on jobs and `source_job_id` on
agent-written rows. Deferred by the user (2026-11-07).

## Failure logging and workspace cleanup

Failed tasks get one `logger.exception` line in `arun_tasks`; the JSONL result
sink in [log_results.py](../../editor-backend/src/memory/agent/dispatch/log_results.py)
records only completed and skipped tasks. A `memoryAgent.failed` event would
have two shapes: the full `AgentRunResult` when publication fails after a
finished run, and a partial transcript from `capture_run_messages` when
`agent.run` raises. Orphan workspaces (crash, failed cleanup, failed commit
verification) have no reaper; a periodic delete of workspaces whose task is not
processing would do. Both deferred until before production (2026-11-12).

## Publication merge policy

Publication is last write wins, so a review or edit made during a run is
overwritten (approvals revert, guarded convention/translation updates apply
unconditionally). Accepted until a merge policy is chosen (2026-11-12); do not
re-raise it as a defect.

## Existing partial translations as input

Considered and deferred (2026-11-13). Three distinct uses: earlier translated
chapters as a style/consistency reference for chapter translation; a rough
translation of the same chapter as a draft to revise; and source/translation
alignment as evidence for term naming (feeding the `terms` stream). The first
two are extra translation-job input streams of type `chapter` under another
name, i.e. the first case needing stream names distinct from types. Unverified:
how translated novels map chapter-to-chapter onto their source work.

## Recording as structured output

Considered 2026-11-14; the user prefers to leave tool-based recording as is.
Shadow workspaces already solve the transaction problem, and a single schema
covering every memory kind is unlikely to be filled reliably by small models. If
recording cost becomes the bottleneck, prefer a narrow experiment (e.g. term
extraction) compared against tool-based output on already-recorded chapters
rather than a single large schema.
