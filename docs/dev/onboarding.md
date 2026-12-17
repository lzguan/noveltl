# Developer Onboarding

**Last updated:** 2026-12-17

Clone the repository and choose one of the setup methods below. For production VPS deployment, see [`deploy/README.md`](../../deploy/README.md).

## Devcontainer setup (Recommended)

Devcontainers allow you to develop inside a preconfigured Docker environment via VS Code.

1. Open the repository in VS Code with the [Dev Containers](vscode:extension/ms-vscode-remote.remote-containers) extension installed.
2. When prompted (or via **Command Palette → Dev Containers: Reopen in Container**), reopen the folder in the container and wait for initialization to finish.
3. Run the interactive bootstrap script in a terminal inside the container:

```bash
./scripts/bootstrap.sh
```

`scripts/bootstrap.sh` ensures local `.env*` files exist (via `scripts/init-env.sh`), runs Alembic migrations, and optionally creates editor/reader admin accounts and fills blank LLM/HF API keys.

Devcontainer configuration lives in [`.devcontainer/`](../../.devcontainer/). It persists GitHub CLI configs and coding-agent sessions across rebuilds via Docker volumes.

> Note for Windows users: clone this repository onto the WSL filesystem rather than the mounted Windows filesystem.

## Local Docker Compose setup

If you are running the stack directly from the host with Docker Engine (or Docker Desktop on WSL2):

1. Generate local `.env`, `.env.editor`, `.env.reader`, and `.env.ner` files with development defaults and secrets:

```bash
./scripts/init-env.sh
```

2. Start the Compose stack:

```bash
docker compose up -d
```

3. Run migrations and create initial admin accounts:

```bash
docker compose exec editor-backend uv run --no-sync alembic upgrade head
docker compose exec -it editor-backend uv run --no-sync python -m scripts.seed_admin

docker compose exec reader-backend uv run --no-sync alembic upgrade head
docker compose exec -it reader-backend uv run --no-sync python scripts/manage_admins.py create-admin --username admin

docker compose exec ner-api uv run --no-sync alembic upgrade head
```

4. Open `http://localhost:5173` for the editor and `http://localhost:5174` for the reader.

See [scripts.md](scripts.md) for running tests, linters, type checks, and OpenAPI client regeneration.
