# Useful scripts

**Last updated:** 2026-12-17

Commands below are written for the repository root unless a different working
directory is specified.

## Local setup

Generate local `.env`, `.env.editor`, `.env.reader`, and `.env.ner` files with
development defaults and secrets (never overwrites existing files):

```bash
./scripts/init-env.sh
```

Inside the devcontainer, run migrations, create admin accounts, and optionally
configure blank external API keys:

```bash
./scripts/bootstrap.sh
```

Run `./scripts/bootstrap.sh --help` for step-selection flags (`-m`, `-e`, `-r`, `-k`).

## Database & admin utilities

Apply committed Alembic migrations:

```bash
uv --directory editor-backend run alembic upgrade head
uv --directory reader-backend run alembic upgrade head
uv --directory ner run alembic upgrade head
```

Generate a new migration after changing SQLAlchemy models:

```bash
uv --directory editor-backend run alembic revision --autogenerate -m "describe change"
```

Create initial admin accounts (default Editor languages are seeded automatically
by migrations):

```bash
uv --directory editor-backend run python -m scripts.seed_admin
uv --directory reader-backend run python -m scripts.manage_admins create-admin --username admin
```

## Regenerate OpenAPI schemas & clients

### Editor API client

Public FastAPI schema changes in `editor-backend/` require regenerating the
committed OpenAPI documents and running Orval:

```bash
uv --directory editor-backend run --no-sync python -m scripts.extract_openapi
pnpm --dir editor-frontend generate:api
```

`generate:api` removes `editor-frontend/src/api/endpoints/` and
`editor-frontend/src/api/models/` before regenerating, preserving handwritten
helpers such as `custom-fetch.ts`. Do not edit generated files manually.

### Reader API client & Editor ingest schemas

After changing `reader-backend/` routes or schemas:

```bash
uv --directory reader-backend run --no-sync python scripts/generate_openapi.py
pnpm --dir reader-frontend generate:api
uv --directory editor-backend run --no-sync python -m scripts.generate_reader_schemas
```

## Checks and tests

Editor backend:

```bash
uv --directory editor-backend run ruff check
uv --directory editor-backend run ruff format
uv --directory editor-backend run pyrefly check
uv --directory editor-backend run pytest
```

Editor frontend:

```bash
pnpm --dir editor-frontend check
pnpm --dir editor-frontend lint
pnpm --dir editor-frontend format
pnpm --dir editor-frontend test
```

Reader backend & frontend:

```bash
uv --directory reader-backend run ruff check
uv --directory reader-backend run ruff format
uv --directory reader-backend run pyrefly check
uv --directory reader-backend run pytest

pnpm --dir reader-frontend check
pnpm --dir reader-frontend lint
pnpm --dir reader-frontend format
pnpm --dir reader-frontend test:ci
```

NER service:

```bash
uv --directory ner run ruff check
uv --directory ner run ruff format
uv --directory ner run pyrefly check
uv --directory ner run pytest
```

Backend tests require the test Postgres and Redis services from Compose
(`editor-test-db`, `editor-test-redis`, `reader-test-db`, `ner-test-db`).

End-to-end Playwright tests start their own backend and frontend processes
against the Editor test database and Redis services:

```bash
docker compose up -d editor-test-db editor-test-redis
pnpm --dir e2e check
pnpm --dir e2e lint
pnpm --dir e2e test
```

Use `pnpm --dir e2e test:headed` or `pnpm --dir e2e test:ui` for interactive
browser debugging.

## Versioned test data

Run these commands from `editor-backend/`:

```bash
uv run --no-sync python -m scripts.export_test_chapter_upload DATASET_DIR NOVEL_ID OUTPUT_FILE
uv run --no-sync python -m scripts.generate_test_data_schema --version 1
uv run --no-sync python -m scripts.lock_test_data DATASET_DIR --all --check
```

`export_test_chapter_upload` accepts `--format v1` and
`--content-version latest|N`. See the
[V1 test-data guide](../../editor-backend/tests/test_data/schema/v1/README.md)
for details.

## Production deployment scripts

Production scripts (`init-env.sh`, `deploy.sh`, `backup.sh`, `pull-backup.sh`)
are documented in each stack's deployment guide:

- [deploy/editor/README.md](../../deploy/editor/README.md#appendix-script-reference)
- [deploy/reader/README.md](../../deploy/reader/README.md#appendix-script-reference)

General package scripts and tool configs live in
[`editor-frontend/package.json`](../../editor-frontend/package.json),
[`reader-frontend/package.json`](../../reader-frontend/package.json), and
[`editor-backend/pyproject.toml`](../../editor-backend/pyproject.toml).
