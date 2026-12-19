#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ ! -f .env ]]; then
	echo "Missing $SCRIPT_DIR/.env (copy .env.example to .env and fill in production values)." >&2
	exit 1
fi

if env_mode="$(stat -c '%a' .env 2>/dev/null)" && [[ "$env_mode" != "600" && "$env_mode" != "400" ]]; then
	echo "Warning: $SCRIPT_DIR/.env has mode $env_mode; consider running: chmod 600 $SCRIPT_DIR/.env" >&2
fi

if [[ $# -gt 1 ]]; then
	echo "Usage: $0 [image-tag]" >&2
	exit 1
fi

if [[ $# -eq 1 ]]; then
	export EDITOR_IMAGE_TAG="$1"
fi

docker compose pull
docker compose up -d --remove-orphans --wait

reloaded=0
for _ in 1 2 3 4 5; do
	if docker compose exec -T editor-frontend caddy reload --config /etc/caddy/Caddyfile; then
		reloaded=1
		break
	fi
	sleep 1
done

if [[ $reloaded -ne 1 ]]; then
	echo "Failed to reload Caddy configuration." >&2
	exit 1
fi

docker compose ps
docker image prune -af --filter "until=168h" || true
