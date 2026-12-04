Automated translation platform for East Asian webnovels. Features include:

- automated text labeling
- manual editing and review tools
- memory recording and agent-assisted memory generation
- context-aware automated translations
- novel uploads to a reader site

## Getting started

To use this project, make sure you have docker installed.

1. Clone the repo:
```bash
git clone https://github.com/lzguan/noveltl.git
```

2. Copy `.env.example`, `.env.reader.example`, `.env.editor.example`, `.env.ner.example` to `.env`, `.env.reader`, `.env.editor`, `.env.ner` respectively.

3. Follow the instructions within each `.env` file to fill out the corresponding values.

4. From the repo root, run
```bash
docker compose up -d
```

5. Run the following commands:

```bash
docker compose exec editor-backend uv run --no-sync alembic upgrade head
docker compose exec -it editor-backend uv run --no-sync python -m scripts.seed_admin
docker compose exec editor-backend uv run --no-sync python -m scripts.seed_languages

docker compose exec reader-backend uv run --no-sync alembic upgrade head
docker compose exec -it reader-backend uv run --no-sync python scripts/manage_admins.py create-admin --username admin

docker compose exec ner-api uv run --no-sync alembic upgrade head
```

6. In your browser, navigate to `http://localhost:5173` for the editor and `http://localhost:5174` for the reader.

For more details, read the docs.