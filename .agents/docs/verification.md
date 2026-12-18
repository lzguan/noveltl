# Verification entry points

Follow the root [AGENTS.md](../../AGENTS.md) for execution constraints and
[docs/dev/scripts.md](../../docs/dev/scripts.md) for the maintained command reference.
Use the [test-writing skill](../skills/test-writing/SKILL.md) when selecting,
writing, or changing regression coverage.

## Scope & test databases

The [memory-job](memory-jobs.md) and [term-translation](term-translations.md) notes
link to focused tests. Backend database behavior needs the real PostgreSQL
fixtures. Task tests replace paid inference with Pydantic AI test/function models;
passing them does not establish naming quality.

- **Studio backend (`editor-backend/`):** The session-scoped `database_schema` fixture in
  [conftest.py](../../editor-backend/tests/conftest.py) is not `autouse`, so unit and
  filesystem-only tests run without DB setup. When DB fixtures are used,
  `test_async_engine` uses `NullPool` (TestClient runs its own event loop), and
  each `test_db` setup detects non-empty tables via `_table_reset_plan` and runs
  `DELETE FROM` on dirty tables in reverse FK order (identities are not
  restarted). Tests that need custom DDL (e.g.
  [test_shadow_schema.py](../../editor-backend/tests/memory/test_shadow_schema.py),
  which runs `alembic upgrade head`) create and drop an isolated schema instead
  of altering `public`. `editor-test-db` runs on tmpfs with `fsync`,
  `synchronous_commit`, and `full_page_writes` off.
- **Sibling services:** `reader-backend` tests run `alembic upgrade head` +
  `alembic check` against `reader-test-db` ([compose.reader.yaml](../../compose.reader.yaml));
  `ner` tests run against `ner-test-db` ([compose.ner.yaml](../../compose.ner.yaml)).
- **Static & doc checks:** Pure file moves or import changes can use static checks
  and a runtime import check. Documentation changes need link/path checks and
  `git diff --check`.

## API generation

After a public Studio schema change, run both steps from the repository root:

```bash
uv --directory editor-backend run --no-sync python -m scripts.extract_openapi
pnpm --dir editor-frontend generate:api
```

Review OpenAPI and generated client changes together. The frontend generator
temporarily removes generated directories before rebuilding them; wait for it
to finish before interpreting the diff or running dependent checks. Do not edit
generated files manually.

Internal config/context changes do not inherently change OpenAPI. Check the
actual schema before regenerating clients for such a change.

For frontend behavior changes, use the
[frontend-conventions skill](../skills/frontend-conventions/SKILL.md). Commands
are listed in [editor-frontend/package.json](../../editor-frontend/package.json).

Frontend tests default to jsdom. Files that never render or touch browser APIs
start with `// @vitest-environment node` to skip jsdom setup; `setupTests.ts`
only installs jsdom storage when jsdom exists. Component tests mount the
narrowest owner (e.g. `GlossaryBrowser`, `MemoryBrowser`) rather than the whole
`MemoryPanel`. On the 4-CPU devcontainer, near-5s tests can time out under load;
check before re-running the suite.

## Known e2e flake

`search navigation selects a rare CJK term in a newly loaded chapter`
([editor-unicode-offsets.spec.ts](../../e2e/tests/editor-unicode-offsets.spec.ts))
has occasionally flaked in CI (typed `X` landed at offset 0 after losing the `𠮷`
selection) and passed on retry.

- Spec hardening: `chapterNumber(base, testInfo)` offsets every chapter in the
  spec by 10 per attempt (`repeatEachIndex`, `retry`) so retries avoid "chapter
  already exists". Distinct assertions check `.cm-selectionBackground` ("did not
  select") and the DOM selection after Edit/focus ("lost before typing").
- Unproven app races that could drop selection under load: `switchChapter`
  returns early when the tab is already `loading`, discarding the highlight
  ([chapterManager.ts](../../editor-frontend/src/edit/managers/chapterManager.ts)); the
  cached open path keeps the highlight only when `isTextSynced()`
  ([novelDataManager.ts](../../editor-frontend/src/edit/controller/novelDataManager.ts)).
- CI runs e2e against its own Postgres service
  ([test-e2e.yml](../../.github/workflows/test-e2e.yml)), retains traces on
  failure and retries (`retain-on-failure-and-retries`), and uploads
  `playwright-report/` and `test-results/` on `if: ${{ !cancelled() }}` so
  passing retries still keep traces.
- Local runs use Compose `editor-test-db`/`editor-test-redis`; the seed drops all
  tables, so never overlap e2e with backend pytest.
