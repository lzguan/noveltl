Automated translation platform for East Asian webnovels. Keep your translations consistent over thousands of chapters. Features include:

- Automated text labeling
- Manual editing and review tools
- Memory recording and agent-assisted memory generation
- Context-aware automated translations
- Novel uploads to a reader site
- More to come!

## Getting started

To use this project, make sure you have docker installed in a Linux environment. Alternatively, Docker Desktop on WSL2 works as well.

1. Clone the repo:
```bash
git clone https://github.com/lzguan/noveltl.git
cd noveltl
```

2. Generate local `.env` files with development defaults and secrets (then add any optional LLM/HF API keys in `.env.editor` / `.env.ner` if needed):
```bash
./scripts/init-env.sh
```

3. From the repo root, start the stack:
```bash
docker compose up -d
```

4. Run database migrations and create admin accounts:

```bash
docker compose exec editor-backend uv run --no-sync alembic upgrade head
docker compose exec -it editor-backend uv run --no-sync python -m scripts.seed_admin

docker compose exec reader-backend uv run --no-sync alembic upgrade head
docker compose exec -it reader-backend uv run --no-sync python -m scripts.manage_admins create-admin --username admin

docker compose exec ner-api uv run --no-sync alembic upgrade head
```

*(If you are developing inside the VS Code devcontainer, you can run `./scripts/bootstrap.sh` instead of step 4.)*

5. In your browser, navigate to `http://localhost:5173` for the editor and `http://localhost:5174` for the reader.

## Self-hosting

Editor and Reader can be deployed independently on Linux VPS hosts using prebuilt container images. See [deploy/README.md](deploy/README.md) for an overview, or jump straight to:

- [deploy/editor/README.md](deploy/editor/README.md) — Editor deployment guide
- [deploy/reader/README.md](deploy/reader/README.md) — Reader deployment guide

## Documentation

For architecture, development setup, and service internals, see [docs/README.md](docs/README.md).

## Contributing

Contributions are welcome via pull requests. If you are using coding agents, please follow the repository conventions in [AGENTS.md](AGENTS.md) and review all generated changes before opening a PR.

## License

Copyright (C) 2026 Leo Guan.

This project is licensed under the GNU Affero General Public License v3.0 (see LICENSE).