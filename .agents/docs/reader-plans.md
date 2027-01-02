# Reader architecture and publishing

Implemented on `master` (checked 2027-01-02): standalone
[reader-backend](../../reader-backend/src/main.py), SSR [reader](../../reader-frontend/app/lib/api.server.ts)
app, DB-backed multi-admin auth, Studio publishing backend & UI, and mobile-first
reader feedback + analytics export.

## Service split and boundaries

Studio stays private (local / Tailscale / home hardware for CPU-heavy workers and editing). The public Reader platform (`reader` + `reader-backend` + `reader-db`, no Redis required) is an independent deployment with no network dependency back to Studio. Studio visibility (`novel_visibility` / `chapter_is_public`) is Studio-internal only; external publishing is an explicit range-based sync.

```mermaid
flowchart LR
    subgraph Studio["Private Studio"]
        FE["frontend (React SPA)"]
        BE["backend (FastAPI)"]
        JW["jobs-worker (Taskiq)"]
        SDB[("db (Studio Postgres)")]
        FE --> BE
        BE --> SDB
        JW --> SDB
    end

    subgraph Public["Public Reader Platform"]
        RAPI["reader-backend (FastAPI)"]
        RDB[("reader-db (Reader Postgres)")]
        RSSR["reader (React Router SSR)"]
        RAPI --> RDB
        RSSR -->|"HTTP + JSON (ETag / Cache-Control)"| RAPI
    end

    BE -.->|"Test & Save / live /status (Bearer partner key)"| RAPI
    JW -.->|"Chunked POST /sync (Bearer partner key)"| RAPI
    BROWSER["Public Browser"] --> RSSR
```

## Source map

| Concern | Source |
| --- | --- |
| Reader API routes (public, ingest, admin) | [public/router.py](../../reader-backend/src/public/router.py), [ingest/router.py](../../reader-backend/src/ingest/router.py), [admin/router.py](../../reader-backend/src/admin/router.py) |
| Reader API schemas, models, partner/admin auth | [schemas.py](../../reader-backend/src/schemas.py), [models.py](../../reader-backend/src/models.py), [auth.py](../../reader-backend/src/auth.py), [admin/auth.py](../../reader-backend/src/admin/auth.py) |
| Reader CLI management scripts | [manage_admins.py](../../reader-backend/scripts/manage_admins.py), [manage_partners.py](../../reader-backend/scripts/manage_partners.py) |
| Reader SSR routes, admin & feedback | [routes.ts](../../reader-frontend/app/routes.ts), [admin.dashboard.tsx](../../reader-frontend/app/routes/admin.dashboard.tsx), [admin.server.ts](../../reader-frontend/app/lib/admin.server.ts), [chapter.tsx](../../reader-frontend/app/routes/chapter.tsx), [ChapterFeedback.tsx](../../reader-frontend/app/components/ChapterFeedback.tsx), [FeedbackMascot.tsx](../../reader-frontend/app/components/FeedbackMascot.tsx) |
| Studio publishing backend | [editor-backend/src/publishing/](../../editor-backend/src/publishing/) (`models.py`, `router.py`, `service.py`, `processing.py`, `tasks.py`, `security.py`, `config.py`) |
| Studio Settings & Publish UI | [SettingsPage.tsx](../../editor-frontend/src/settings/pages/SettingsPage.tsx), [publishing components](../../editor-frontend/src/publishing/components/), [PublishNovelDialog.tsx](../../editor-frontend/src/edit/panels/PublishNovelDialog.tsx) |
| Feedback pull into analytics | [pull_reader_feedback.py](../../analytics/src/scripts/pull_reader_feedback.py) (see [analytics](analytics.md)) |

## Communication protocol (`protocolVersion: 1`)

Partner keys are Bearer `rapi_...` tokens hashed with SHA-256 in `reader_partner_keys`, manageable via `manage_partners.py` or `/admin`.

```mermaid
sequenceDiagram
    participant Studio as Studio backend / jobs-worker
    participant RAPI as reader-backend
    participant RDB as reader-db
    participant SSR as reader SSR

    Note over Studio,RAPI: Auth: Authorization Bearer partner-key (Cache-Control: no-store)
    Studio->>RAPI: GET /ingest/health
    RAPI-->>Studio: ok, protocolVersion=1, name, publicBaseUrl

    Studio->>RAPI: GET /ingest/novels/{externalId}/status
    RAPI->>RDB: Read reader_novels + chapter hashes/versions
    RAPI-->>Studio: exists, novelId, publicUrl, chapters[]

    Studio->>RAPI: POST /ingest/novels/{externalId}/sync (novel?, upserts[])
    RAPI->>RDB: Upsert novel + chapters (sha256 content_hash, bump toc_version once)
    RAPI-->>Studio: novelId, publicUrl, upsertedChapterNums[]

    SSR->>RAPI: GET /novels/{novelId}/chapters/{chapterNum} (If-None-Match)
    RAPI->>RDB: Read chapter + prev/next nav
    RAPI-->>SSR: 200 JSON + ETag + Cache-Control (or 304)
```

Key invariants:
- `external_id` on `reader_novels` is partner-scoped (`UNIQUE(partner_id, external_id)`), immutable, and ingest-only. Chapters key on `(novel_id, chapter_num)`.
- Partner ingest is strictly **additive/update-only** (no partner delete endpoints); only Reader Admin deletes novels or chapters (`DELETE /admin/novels/{novelId}`, `DELETE /admin/novels/{novelId}/chapters/{chapterNum}`).
- `content_hash` (SHA-256 of `body`) is computed by `reader-backend` for ETags and analytics; `external_version` stores Studio's `chapter_content_id` for live diffing without mirroring published state in Studio's DB.
- Postgres `func.now()` is the single source of truth for timestamps in `reader-backend`.
- **Reader Admin auth:** Multi-admin credentials live in `reader_admins` using stdlib `hashlib.scrypt` via `asyncio.to_thread` (with dummy-hash verification on unknown/disabled usernames). HMAC-SHA256 tokens signed with `READER_ADMIN_SECRET` (`{"sub", "usr", "ver", "exp"}`) are checked against `reader_admins` (`disabled_at IS NULL` and matching `token_version`) in `require_admin` so password rotation or disabling revokes active tokens immediately. `/admin/*` returns `503` when `READER_ADMIN_SECRET` is blank/unset and `401` on unknown/disabled/zero-admin logins. SSR stores the token in `HttpOnly; SameSite=Lax; Path=/admin` (+ `Secure` in prod) cookies with zero auth cookies on public routes.
- **Studio publishing:** DB targets only (`publishing_targets` with Fernet-encrypted `rapi_...` key + `key_prefix`, `user_publishing_targets` with `owner`/`publisher` roles); SSRF guard in `security.py` controlled by `EDITOR_ALLOW_PRIVATE_PUBLISH_TARGETS=true` for local Compose. Publishing is decoupled from `chapter_is_public`. Range-based `publish_jobs` run on `jobs-worker` (Taskiq) with a partial unique index on active `(novel_id, target_id)` and `async_sessionmaker` short-lived sessions stepping `cursor_chapter_num` in 50-chapter chunks to `/sync`.
- **Reader feedback & rate limiting:** Append-only `reader_feedback` table with typed envelope (`feedback_id`, `novel_id`, `chapter_id`, `chapter_num`, `content_hash`, `external_version`, `kind`, `client_hash`, `created_at`) + Pydantic-validated JSONB `payload` (`reaction`, `issue` across 10 categories with optional `message` and optional word/paragraph `anchor`, `comment` with required `message`). In `reader-frontend/`, `chapter.tsx` supports opening `AnchoredFeedbackSheet` directly via word double-click / mobile double-tap (`touch-action: manipulation`) as well as the header "Feedback" mode toggle; `SettingsBar.tsx` / `settings.ts` persist `fontSize`, `lineHeight`, `theme`, and `fontFamily` (`"serif"` = bundled `Literata Variable`, `"sans"` = bundled `Open Sans Variable`). `ratelimit.py` enforces in-memory sliding-window limits on `POST /novels/{novelId}/chapters/{chapterNum}/feedback` (`client_hash`) and `POST /admin/login` (client IP, with Caddy `header_up X-Forwarded-For {client_ip}`). Exported via `GET /admin/feedback/export` NDJSON stream (including `externalId` from `reader_novels.external_id`).

## Schema and migrations

Models live in [reader-backend/src/models.py](../../reader-backend/src/models.py) with Alembic migrations in [reader-backend/alembic/versions](../../reader-backend/alembic/versions/) (`compare_type=True` and `compare_server_default=True` in [reader-backend/alembic/env.py](../../reader-backend/alembic/env.py)). [reader-backend/tests/conftest.py](../../reader-backend/tests/conftest.py) runs `alembic upgrade head` + `alembic check` against `READER_TEST_DB_URL` (`reader-test-db` in [compose.reader.yaml](../../compose.reader.yaml)), falling back to `reader_test` on `EDITOR_TEST_DB_URL`.

## Exploratory future ideas (uncommitted)

- **Decentralized / federated Reader recommendations:** Exploring P2P-style recommender schemes (starting reference: Mekouar, Iraqi, & Boutaba, *"A Recommender Scheme for Peer-to-Peer Systems"*, SAINT 2008 — `https://rboutaba.cs.uwaterloo.ca/Papers/Conferences/2008/Loubna08.pdf`, asymmetric peer similarity + item popularity from implicit signals) as a potential way for independent self-hosted Reader instances to surface cross-site novel discovery without a central directory/aggregator.
  - Unsettled questions if revisited later: public readers have no cross-instance accounts, so implicit signals would need a different unit (e.g., instance-to-instance catalog/tag/co-click exchange, partner referral graphs, or browser-local reading history), alongside spam/trust resistance between untrusted instances.
