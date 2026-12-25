# Translation conventions

Novel-level guidance for one memory group's target language, written by users
and by the conventions agent. Conventions are global rules, not per-term data or memories.

## Source map

| Responsibility | Source |
| --- | --- |
| Table and category enum | [plugins/conventions/models.py](../../editor-backend/src/memory/plugins/conventions/models.py), [types.py](../../editor-backend/src/memory/plugins/conventions/types.py) |
| Shared data access (no permissions, no commits) | [plugins/conventions/access.py](../../editor-backend/src/memory/plugins/conventions/access.py) |
| Permission helpers, user service, HTTP routes | [permissions.py](../../editor-backend/src/memory/plugins/conventions/permissions.py), [service.py](../../editor-backend/src/memory/plugins/conventions/service.py), [router.py](../../editor-backend/src/memory/plugins/conventions/router.py) |
| Agent output and writes | [capabilities/conventions.py](../../editor-backend/src/memory/agent/capabilities/conventions.py) (`write_conventions_output`); `update_convention` / `delete_convention` in access.py take `only_creator` / `only_pending` filters |
| Conventions agent (context, prompt, tools, factory, runner) | [toolsets/conventions/](../../editor-backend/src/memory/agent/toolsets/conventions/), [prompts/conventions.py](../../editor-backend/src/memory/agent/prompts/conventions.py), [agents/conventions.py](../../editor-backend/src/memory/agent/agents/conventions.py), [stages/conventions.py](../../editor-backend/src/memory/agent/stages/conventions.py) |
| Naming consumption | [toolsets/translations/tools.py](../../editor-backend/src/memory/agent/toolsets/translations/tools.py), [prompts/term_translation.py](../../editor-backend/src/memory/agent/prompts/term_translation.py), [agents/term_translation.py](../../editor-backend/src/memory/agent/agents/term_translation.py) |
| Review UI | [ConventionsBrowser.tsx](../../editor-frontend/src/memory/components/ConventionsBrowser.tsx), [useConventions.ts](../../editor-frontend/src/memory/hooks/useConventions.ts) |
| Job option | [CreateMemoryJobForm.tsx](../../editor-frontend/src/memory/agent/components/CreateMemoryJobForm.tsx) |

## Decisions

- Stored in `translation_conventions`, not `memories`: conventions are not
  chapter-gated, so they avoid `write_memory`'s start-chapter coupling,
  `end_num` supersede rules, and leaking into chapter translation via
  `fetch_batch_memory_rows`.
- Fields: `category` (`naming` | `style`), `title`, `rule`, nullable
  `rationale`, `review_status`, `creator_type`. No chapter range, slug, or term
  membership. Examples belong in the rule text for now. A separate examples
  table is deferred unless examples need independent evidence/review/retrieval;
  prompt guidance is the current approach to keeping rules compact.
- Arc scoping (quick-transmigration worlds, infinite-flow instances) was
  considered and deferred to a future arc concept shared with the glossary; see
  [follow-ups](memory-workflow-followups.md).
- `access.py` executes statements beneath both the user service and the agent
  and applies no caller policy; it raises `ConventionNotFoundException` when a
  conditional update or delete matches nothing. The service scopes statements with the
  `convention_mod_access_*` helpers. Manual edits set `creator_type=user`;
  review-status changes keep the creator.
- Lists include rejected rows unless `reviewStatuses` filters them. Without read
  access the list is an empty page, matching memory listings.

## Naming consumption

`TranslateTermsConfig.include_conventions` defaults to false so stored jobs keep
their behavior. When enabled, `term_translation_context` adds the group's
pending and approved naming conventions (`AgentConvention`: title, rule,
rationale), and the naming agent receives
`TERM_TRANSLATION_CONVENTIONS_INSTRUCTIONS`. When disabled, both the context JSON
and the instructions are unchanged. Chapter translation's loader can snapshot
pending/approved conventions of both categories into a `conventions` stream,
repeated per chapter. Translation consumes this optional stream in a dedicated
prompt section, instructing the model to follow naming and style conventions.
Automated tests establish delivery and artifact preservation; actual model
adherence remains for manual testing.

## Conventions agent

A `summarize_conventions` stage (one task on the range's last chapter; see
[memory jobs](memory-jobs.md)) reviews chapters [`since_chapter_num`, anchor];
an unset start means the first chapter.

- Context (`conventions_context`): every convention in the group, rejected ones
  included, each with a handle from `MemAgentDeps.convention_handles`
  (`UUIDCache(prefix="c")`), plus up to 200 glossary terms occurring in the
  range (`glossary.get_terms_in_chapter_range`, sorted by
  `(term_kind, first_chapter_num, term)`) with kind, first chapter, newest
  active definition (cut to 200 characters), known `aliases`, and current
  translation. The runner skips the model when no terms occur; the range is
  stated in the request prompt from the task's chapter number.
- Tools: `search_glossary_terms`, `term_occurrences`
  (`plugins/term_search/access.py` `count_text_occurrences`, up to the anchor, any text), and
  the existing definitions, relations, and translations reads. No chapter
  excerpts, so style evidence is weak.
  `term_occurrences` validates each searched string as nonempty; invalid tool
  arguments are returned to the model for correction. The underlying
  `count_text_occurrences` also rejects empty strings with `ValueError` before
  querying, so direct callers cannot trigger SQL division by zero. An empty
  input list still returns no results; nonempty whitespace is searched literally.
- Output: `ConventionsOutput` create / revise / withdraw, each draft with a
  `category` (naming or style). `write_conventions_output` is the output
  validator and the only write path: in a savepoint it inserts creates and
  revises or deletes with `only_creator=AGENT, only_pending=True`. An unknown or
  non-editable handle rolls back the attempt and raises `ModelRetry`
  (pydantic-ai reports it on the output tool's return part); otherwise the
  writes commit with the task. Withdraw deletes the row.
- "The agent's own" conventions means any agent run's: rows carry only
  `creator_type=AGENT`.

Tested only against FunctionModel ([test_conventions_agent.py](../../editor-backend/tests/memory/test_conventions_agent.py),
[output](../../editor-backend/tests/memory/test_conventions_agent_output.py),
[context](../../editor-backend/tests/memory/test_conventions_context.py)).
Prompt guidance (closed-family rules, preserving established renderings and
identity disclosure, avoiding unsupported style claims without source excerpts)
lives in [prompts/conventions.py](../../editor-backend/src/memory/agent/prompts/conventions.py)
and has not been evaluated in a controlled naming-only A/B yet.

## Follow-ups

- **Honorifics / kinship word order (`[name] sister` calques):**
  - Source post-nominal suffixes (e.g. `姐姐`, `哥哥`, `小姐`, `师兄`) can produce literal source-order calques (`"[Name] sister"`) across three spots: [prompts/conventions.py](../../editor-backend/src/memory/agent/prompts/conventions.py) (suffix examples use `…级, …阶` and preserve existing treatments without flagging unnatural word-order calques), [prompts/term_translation.py](../../editor-backend/src/memory/agent/prompts/term_translation.py) (no target-language word-order guidance for compound `[name] + [title/kinship]`, plus [toolsets/translations/tools.py](../../editor-backend/src/memory/agent/toolsets/translations/tools.py) only loads `NAMING` conventions so `STYLE` address rules are invisible), and [translations/actions/translate.py](../../editor-backend/src/translations/actions/translate.py) (exact-form canonical substitution has no word-order adaptation clause).
  - Potential direction: add target-language word-order guidance to those prompts and/or introduce a dedicated honorifics/forms-of-address toolset or structured treatment rather than flat `term -> translation` suffix mappings.
