# NovelTL Editor - Deployment Guide

For architecture and service internals, see [docs/README.md](../../docs/README.md).

## Prerequisites

Never set up a Linux VPS before? Start with [VPS Setup for Dummies](../vps-setup.md).

- Linux VPS with 4 GB RAM / 2 vCPU (recommended) with the following installed:
  - Docker Engine + Docker Compose plugin
  - `git`
  - `openssl`
- DNS `A` / `AAAA` record pointing your domain (e.g. `edit.example.com`) at the VPS IP
  - If proxied through Cloudflare, set SSL/TLS encryption mode to **Full (strict)**.
- Firewall open on `80/tcp`, `443/tcp`, and `443/udp` (and SSH)
- If your GHCR packages are private, log in once on the VPS with a GitHub PAT that has `read:packages`:

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u <github-username> --password-stdin
```

## 1. Fetch Deploy Files

### Option A: From GitHub (Recommended)

On the VPS, sparse-checkout `deploy/editor/`:

```bash
git clone --filter=blob:none --sparse --depth=1 https://github.com/lzguan/noveltl.git /opt/noveltl
cd /opt/noveltl
git sparse-checkout set deploy/editor
cd deploy/editor
```

### Option B: From a Local Checkout

From your local repo checkout (useful when testing uncommitted deploy changes):

```bash
ssh user@editor-vps 'mkdir -p /opt/noveltl/deploy/editor'
rsync -av --exclude='.env' --exclude='backups/' deploy/editor/ user@editor-vps:/opt/noveltl/deploy/editor/
```

## 2. Initialize `.env`

On the VPS:

```bash
cd /opt/noveltl/deploy/editor
./init-env.sh
```

Follow the instructions to populate the `.env` file. This will fill in any app-specific secrets automatically, so you may want to backup the `.env` file.

Open `.env` to fill in any external keys you need:
- Object storage (Cloudflare R2 / external S3,  skip if you chose self-hosted Garage): 
  - `S3_ENDPOINT_URL`
  - `AWS_ACCESS_KEY_ID`
  - `AWS_SECRET_ACCESS_KEY`
- LLM providers (optional, for translation & memory-agent workers): 
  - `QWEN_API_KEY`
  - `QWEN_API_URL`
  - `OPENROUTER_API_KEY`
  - `DEEPSEEK_API_KEY`
  - `INCEPTION_API_KEY`.
- NER service (optional):
  - `NER_API_URL`
  - `NER_API_KEY`

At the moment we do not have deployment instructions for NER service/connecting to NER service; this is a TODO item.

Re-running `./init-env.sh` later skips existing non-empty values and only offers to fill missing/empty managed keys. Pass `--overwrite` (with confirmation) only if you intentionally want to regenerate `.env` from scratch.

## 3. Deploy and First-Boot Bootstrap

Run:

```bash
cd /opt/noveltl/deploy/editor
./deploy.sh
```

On first boot only, create an admin account:

```bash
docker compose exec editor-backend uv run --no-sync python -m scripts.seed_admin
```

## Upgrading & Rolling Back

```bash
# Deploy latest images
cd /opt/noveltl/deploy/editor
git pull --ff-only   # if synced from GitHub; re-run rsync if synced locally
./deploy.sh

# Pin or roll back to a specific commit SHA
./deploy.sh <40-char-commit-sha>
```

## Backups & Restore

### On-VPS local backups (`backup.sh`)

```bash
/opt/noveltl/deploy/editor/backup.sh
```

Example daily cron job on the VPS (`crontab -e`):

```cron
0 4 * * * /opt/noveltl/deploy/editor/backup.sh >/dev/null 2>&1
```

### Off-site backups (`pull-backup.sh`)

Run from your local machine or backup host:

```bash
./deploy/editor/pull-backup.sh user@editor-vps /opt/noveltl/deploy/editor
```

### Restoring a Postgres dump

```bash
cd /opt/noveltl/deploy/editor
docker compose stop editor-backend editor-frontend filters-worker jobs-worker jobs-scheduler memory-agent-worker translations-worker translations-scheduler

docker compose exec -T editor-db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < backups/editor-YYYY-MM-DDTHH-MM-SSZ.dump

docker compose up -d --wait
```

## Logs & Status

```bash
# Service status and health
docker compose ps

# Follow logs for a service
docker compose logs -f editor-backend
docker compose logs --since 1h -t translations-worker
```

## Appendix: Script Reference

### `init-env.sh [--overwrite]`

Creates or updates `.env` from `.env.example` (written atomically with mode `600`).

- **Fresh run:** Prompts for `EDITOR_DOMAIN` and storage mode (external S3/R2 or self-hosted Garage), then generates random secrets for Postgres (`EDITOR_DB_PASSWORD`, `EDITOR_DB_URL`), JWT signing (`EDITOR_SECRET_KEY`), and publishing key encryption (`EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET`). If Garage is selected, also sets `COMPOSE_PROFILES=garage` and generates `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `GARAGE_RPC_SECRET`, and `GARAGE_ADMIN_TOKEN`.
- **Re-run (existing `.env`):** Leaves already-set non-empty values untouched and prompts (`[Y/n]`) before filling missing or empty managed keys.
- **`--overwrite`:** Prompts for confirmation (`[y/N]`) and regenerates `.env` from `.env.example` from scratch (rotates generated secrets).

### `deploy.sh [image-tag]`

Pulls images and starts or updates the stack.

- Verifies `.env` exists (warns if its permissions are not `600` or `400`).
- Optionally exports `EDITOR_IMAGE_TAG` when `[image-tag]` (e.g. a 40-char commit SHA) is provided.
- Runs `docker compose pull` and `docker compose up -d --remove-orphans --wait` (which runs `editor-migrate` before starting services).
- Reloads Caddy (`caddy reload` inside `editor-frontend`, retrying up to 5 times) and prints `docker compose ps`.

### `ci-deploy.sh [image-tag]`

Non-interactive wrapper intended for a restricted SSH `authorized_keys` forced command (`restrict,command="/opt/noveltl/deploy/editor/ci-deploy.sh"`) used by GitHub Actions (`.github/workflows/deploy-editor.yml`).

- Reads an optional image tag from `SSH_ORIGINAL_COMMAND` (or `$1`), validates it against `^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$`, runs `git pull --ff-only`, and hands off to `deploy.sh`.

### `backup.sh [--stdout]`

Dumps the `editor-db` PostgreSQL database using `pg_dump --format=custom --no-owner`.

- **Default mode:** Writes atomically to `${BACKUP_DIR:-./backups}/editor-<UTC-timestamp>.dump` (mode `600`), verifies the `PGDMP` header, and deletes dumps older than `BACKUP_KEEP_DAYS` (default `14`).
- **`--stdout`:** Streams the raw custom dump to stdout (used by `pull-backup.sh`).

### `pull-backup.sh <ssh-target> [remote-dir] [local-backup-dir]`

Runs on a local machine or separate backup host to pull an off-site copy over SSH.

- Invokes `<remote-dir>/backup.sh --stdout` over SSH (`remote-dir` defaults to `/opt/noveltl-editor`; pass `/opt/noveltl/deploy/editor` when using the sparse-checkout layout).
- Validates the `PGDMP` header, saves atomically (mode `600`) to `local-backup-dir` (default `./backups`), and prunes local dumps older than `BACKUP_KEEP_DAYS` (default `30`).
