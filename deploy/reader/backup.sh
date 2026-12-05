#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

dump_db() {
	docker compose exec -T reader-db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner'
}

if [[ "${1:-}" == "--stdout" ]]; then
	if [[ $# -ne 1 ]]; then
		echo "Usage: $0 [--stdout]" >&2
		exit 1
	fi
	dump_db
	exit 0
fi

if [[ $# -ne 0 ]]; then
	echo "Usage: $0 [--stdout]" >&2
	exit 1
fi

BACKUP_DIR="${BACKUP_DIR:-$SCRIPT_DIR/backups}"
BACKUP_KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
TIMESTAMP="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
TARGET="$BACKUP_DIR/reader-$TIMESTAMP.dump"
TMP_FILE="$TARGET.tmp"

umask 077
mkdir -p "$BACKUP_DIR"
trap 'rm -f "$TMP_FILE"' EXIT

dump_db >"$TMP_FILE"

if [[ "$(head -c 5 "$TMP_FILE")" != "PGDMP" ]]; then
	echo "Backup failed: output is not a valid PostgreSQL custom dump." >&2
	exit 1
fi

mv "$TMP_FILE" "$TARGET"
chmod 600 "$TARGET"

find "$BACKUP_DIR" -maxdepth 1 -type f -name 'reader-*.dump' -mtime "+$BACKUP_KEEP_DAYS" -delete

echo "Saved backup: $TARGET"
