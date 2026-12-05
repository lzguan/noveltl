#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ $# -lt 1 || $# -gt 3 ]]; then
	echo "Usage: $0 <ssh-target> [remote-dir] [local-backup-dir]" >&2
	echo "Example: $0 deploy@your-vps /opt/noveltl-reader" >&2
	exit 1
fi

SSH_TARGET="$1"
REMOTE_DIR="${2:-/opt/noveltl-reader}"
BACKUP_DIR="${3:-$SCRIPT_DIR/backups}"
BACKUP_KEEP_DAYS="${BACKUP_KEEP_DAYS:-30}"
TIMESTAMP="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
TARGET="$BACKUP_DIR/reader-$TIMESTAMP.dump"
TMP_FILE="$TARGET.tmp"

umask 077
mkdir -p "$BACKUP_DIR"
trap 'rm -f "$TMP_FILE"' EXIT

ssh "$SSH_TARGET" -- "$(printf '%q' "$REMOTE_DIR/backup.sh") --stdout" >"$TMP_FILE"

if [[ "$(head -c 5 "$TMP_FILE")" != "PGDMP" ]]; then
	echo "Pull failed: stream is not a valid PostgreSQL custom dump." >&2
	exit 1
fi

mv "$TMP_FILE" "$TARGET"
chmod 600 "$TARGET"

find "$BACKUP_DIR" -maxdepth 1 -type f -name 'reader-*.dump' -mtime "+$BACKUP_KEEP_DAYS" -delete

echo "Pulled backup: $TARGET ($(du -h "$TARGET" | cut -f1))"
