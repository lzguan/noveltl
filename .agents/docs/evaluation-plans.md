# Evaluation plans

Discussed directions, not an approved design. Evals read from the
[analytics store](analytics.md); the earlier `agent-evals/` harness has been
deleted. Chapter-translation behavior is in
[chapter translation](chapter-translation.md).

## Current state

- [pronoun_judge.py](../../analytics/src/evals/pronoun_judge.py) is the first
  Pydantic Evals dataset: cases from `chapter_data`, a task returning stored
  translations, a deterministic tic-rate evaluator, and a whole-chapter DeepSeek
  judge listing 他/她 mismatches (outputs go to ignored `analytics/.data/evals/`).
  Planted she-to-he flips showed partial recall and occasional wrong-character
  attribution. Planned refinements: paragraph-pair judging, gender/persona
  memories as context, low thinking, and the planted-error check as a canary.
- **Tooling split:** deterministic metrics as SQL/Python over DuckDB (future
  `metrics` table); Pydantic Evals (ships with `pydantic-ai`; Harbor was
  rejected for targeting container-sandboxed agents) or Inspect AI for LLM
  judges and CI-style agent evals.
- **Metric priorities:** term adherence and cross-chapter name drift, paragraph
  alignment and length ratio, then blind pairwise judging once A/Bs exist.
  Experiments need a frozen memory group (or deterministic filter such as
  `filter_memories`) so arms see identical inputs, plus a run spec fixing slice,
  shared config, one varied factor, and repeats (identical naming runs differed
  on 9–21 of 82 terms).
- **Stateful-eval pitfall:** Pydantic Evals runs cases concurrently, so any
  live-DB runner task must isolate each case/run into its own memory group with
  capped concurrency.

## Proposed slices

1. Expand offline scoring over stored translation outputs (term adherence,
   pronoun counts, request size) — started by `pronoun_judge.py`.
2. A runner task creating a translation job against a per-case memory group
   cloned from an audited snapshot (unsettled: API vs. direct backend calls, and
   snapshot format).
3. An LLM judge with source text, using a different model than the translator.
4. Memory-agent evaluators on the same framework.
5. Evaluate the calibration loop below.

Cleanup note: [editor-backend/src/datasets](../../editor-backend/src/datasets) was moved out
of `editor-backend/test_support/` for the now-deleted `agent-evals/`; only backend
tests and scripts import it, so it can move back under `test_support/` when
convenient.

## Calibration loop `(sample → refine) × N → translate`

Translate a few 5–10 chapter intervals (roughly 5% of the novel, placed at arc
starts), have a reviewer with source access propose convention/glossary changes,
confirm on fresh intervals, then translate the whole novel (1–2 rounds).

Most of it wraps existing translation jobs (the loader snapshots inputs on first
run). Gaps:
- Refinement writes memory-side data, so it is a memory stage or separate job
  type, not a translation stage.
- Chaining needs job-to-job dependencies (see
  [follow-ups](memory-workflow-followups.md#dependencies-between-whole-jobs)).
- The loader includes pending conventions/term mappings immediately; gating
  human approval between rounds would need an approved-only option or proposal
  state.

## Early informal observations (pre-`filter_memories`)

- Unpruned memories grew late-chapter translate requests dramatically (~560
  memories / ~4.3 MB vs. 200 KB without memories); deterministic
  `filter_memories` now exists as a pre-translation filter stage.
- Exact-substring term matching can pull in spurious single-character terms
  inside unrelated words; models generally ignored them, while real dialogue
  still lacked human touch/slang in early `qwen-flash` runs (untested levers:
  translate-stage style instructions, per-character voice conventions, stronger
  models).
