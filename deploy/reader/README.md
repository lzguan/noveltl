# NovelTL Reader - Deployment Guide

For architecture and service internals, see [docs/README.md](../../docs/README.md).

## Prerequisites

Never set up a Linux VPS before? Start with [VPS Setup for Dummies](../vps-setup.md).

- Linux VPS with 1–2 GB RAM / 1 vCPU with the following installed:
  - Docker Engine + Docker Compose plugin
  - `git`
  - `openssl`
- DNS `A` / `AAAA` record pointing your domain (e.g. `read.example.com`) at the VPS IP
  - If proxied through Cloudflare, set SSL/TLS encryption mode to **Full (strict)**.
- Firewall open on `80/tcp`, `443/tcp`, and `443/udp` (and SSH)
- If your GHCR packages are private, log in once on the VPS with a GitHub PAT that has `read:packages`:

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u <github-username> --password-stdin
```

## 1. Fetch Deploy Files

### Option A: From GitHub (Recommended)

On the VPS, sparse-checkout `deploy/reader/`:

```bash
git clone --filter=blob:none --sparse --depth=1 https://github.com/lzguan/noveltl.git /opt/noveltl
cd /opt/noveltl
git sparse-checkout set deploy/reader
cd deploy/reader
```

### Option B: From a Local Checkout

From your local repo checkout (useful when testing uncommitted deploy changes):

```bash
ssh user@reader-vps 'mkdir -p /opt/noveltl/deploy/reader'
rsync -av --exclude='.env' --exclude='backups/' deploy/reader/ user@reader-vps:/opt/noveltl/deploy/reader/
```

## 2. Initialize `.env`

On the VPS:

```bash
cd /opt/noveltl/deploy/reader
./init-env.sh
```

Follow the instructions to populate the `.env` file. This will fill in any app-specific secrets automatically, so you may want to backup the `.env` file.

Open `.env` to configure any optional branding overrides you need:
- Branding & mascot (optional):
  - `READER_SITE_NAME`
  - `READER_SITE_LOGO_URL`
  - `READER_SITE_FAVICON_URL`
  - `READER_MASCOT_MODULE_URL`

Re-running `./init-env.sh` later skips existing non-empty values and only offers to fill missing/empty managed keys. Pass `--overwrite` (with confirmation) only if you intentionally want to regenerate `.env` from scratch.

## 3. Deploy and First-Boot Bootstrap

Run:

```bash
cd /opt/noveltl/deploy/reader
./deploy.sh
```

On first boot only, create an admin account (used for `/admin` login and issuing ingest API keys for Editor publishing):

```bash
docker compose exec reader-backend uv run --no-sync python -m scripts.manage_admins create-admin --username admin
```

## Upgrading & Rolling Back

```bash
# Deploy latest images
cd /opt/noveltl/deploy/reader
git pull --ff-only   # if synced from GitHub; re-run rsync if synced locally
./deploy.sh

# Pin or roll back to a specific commit SHA
./deploy.sh <40-char-commit-sha>
```

## Backups & Restore

### On-VPS local backups (`backup.sh`)

```bash
/opt/noveltl/deploy/reader/backup.sh
```

Example daily cron job on the VPS (`crontab -e`):

```cron
0 4 * * * /opt/noveltl/deploy/reader/backup.sh >/dev/null 2>&1
```

### Off-site backups (`pull-backup.sh`)

Run from your local machine or backup host:

```bash
./deploy/reader/pull-backup.sh user@reader-vps /opt/noveltl/deploy/reader
```

### Restoring a Postgres dump

```bash
cd /opt/noveltl/deploy/reader
docker compose stop reader-backend reader-frontend caddy

docker compose exec -T reader-db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < backups/reader-YYYY-MM-DDTHH-MM-SSZ.dump

docker compose up -d --wait
```

## Logs & Status

```bash
# Service status and health
docker compose ps

# Follow logs for a service
docker compose logs -f reader-backend
docker compose logs --since 1h -t reader-frontend
```

## Appendix: Script Reference

### `init-env.sh [--overwrite]`

Creates or updates `.env` from `.env.example` (written atomically with mode `600`).

- **Fresh run:** Prompts for `READER_DOMAIN` and `READER_INSTANCE_NAME` (deriving `READER_PUBLIC_BASE_URL`), then generates random secrets for Postgres (`READER_DB_PASSWORD`, `READER_DB_URL`), admin JWT signing (`READER_ADMIN_SECRET`), and feedback hashing (`READER_FEEDBACK_HASH_SALT`).
- **Re-run (existing `.env`):** Leaves already-set non-empty values untouched and prompts (`[Y/n]`) before filling missing or empty managed keys.
- **`--overwrite`:** Prompts for confirmation (`[y/N]`) and regenerates `.env` from `.env.example` from scratch (rotates generated secrets).

### `deploy.sh [image-tag]`

Pulls images and starts or updates the stack.

- Verifies `.env` exists (warns if its permissions are not `600` or `400`).
- Optionally exports `READER_IMAGE_TAG` when `[image-tag]` (e.g. a 40-char commit SHA) is provided.
- Runs `docker compose pull` and `docker compose up -d --remove-orphans --wait` (which runs `reader-migrate` before starting services).
- Reloads Caddy (`caddy reload` inside `caddy`, retrying up to 5 times) and prints `docker compose ps`.

### `ci-deploy.sh [image-tag]`

Non-interactive wrapper intended for a restricted SSH `authorized_keys` forced command (`restrict,command="/opt/noveltl/deploy/reader/ci-deploy.sh"`) used by GitHub Actions (`.github/workflows/deploy-reader.yml`).

- Reads an optional image tag from `SSH_ORIGINAL_COMMAND` (or `$1`), validates it against `^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$`, runs `git pull --ff-only`, and hands off to `deploy.sh`.

### `backup.sh [--stdout]`

Dumps the `reader-db` PostgreSQL database using `pg_dump --format=custom --no-owner`.

- **Default mode:** Writes atomically to `${BACKUP_DIR:-./backups}/reader-<UTC-timestamp>.dump` (mode `600`), verifies the `PGDMP` header, and deletes dumps older than `BACKUP_KEEP_DAYS` (default `14`).
- **`--stdout`:** Streams the raw custom dump to stdout (used by `pull-backup.sh`).

### `pull-backup.sh <ssh-target> [remote-dir] [local-backup-dir]`

Runs on a local machine or separate backup host to pull an off-site copy over SSH.

- Invokes `<remote-dir>/backup.sh --stdout` over SSH (`remote-dir` defaults to `/opt/noveltl-reader`; pass `/opt/noveltl/deploy/reader` when using the sparse-checkout layout).
- Validates the `PGDMP` header, saves atomically (mode `600`) to `local-backup-dir` (default `./backups`), and prunes local dumps older than `BACKUP_KEEP_DAYS` (default `30`).
