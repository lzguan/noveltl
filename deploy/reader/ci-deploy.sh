#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

TAG="${SSH_ORIGINAL_COMMAND:-${1:-}}"

if [[ -n "$TAG" && ! "$TAG" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$ ]]; then
	echo "Invalid image tag: $TAG" >&2
	exit 1
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
	echo "CI deploy requires a git checkout in $SCRIPT_DIR (see deploy/reader/README.md Option A)." >&2
	exit 1
fi

git pull --ff-only

if [[ -n "$TAG" ]]; then
	exec "$SCRIPT_DIR/deploy.sh" "$TAG"
fi

exec "$SCRIPT_DIR/deploy.sh"
