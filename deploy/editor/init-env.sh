#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"
OVERWRITE=0

while [[ $# -gt 0 ]]; do
	case "$1" in
		--overwrite)
			OVERWRITE=1
			shift
			;;
		-h|--help)
			echo "Usage: $0 [--overwrite]"
			echo "  Creates $ENV_FILE or fills missing/empty managed keys without overwriting set values."
			echo "  --overwrite  Regenerate $ENV_FILE from scratch (replaces existing values)."
			exit 0
			;;
		*)
			echo "Unknown option: $1" >&2
			echo "Usage: $0 [--overwrite]" >&2
			exit 1
			;;
	esac
done

if ! command -v openssl >/dev/null 2>&1; then
	echo "openssl is required to generate random secrets." >&2
	exit 1
fi

get_env_value() {
	local file="$1" key="$2" line
	[[ -f "$file" ]] || return 1
	while IFS= read -r line || [[ -n "$line" ]]; do
		if [[ "$line" == "$key="* ]]; then
			printf '%s' "${line#"$key="}"
			return 0
		fi
	done <"$file"
	return 1
}

has_nonempty_key() {
	local val
	val="$(get_env_value "$1" "$2")" || return 1
	[[ -n "$val" ]]
}

set_env_key() {
	local file="$1" key="$2" value="$3" tmp="$1.edit" found=0 line
	: >"$tmp"
	while IFS= read -r line || [[ -n "$line" ]]; do
		if [[ $found -eq 0 && "$line" == "$key="* ]]; then
			printf '%s=%s\n' "$key" "$value" >>"$tmp"
			found=1
		else
			printf '%s\n' "$line" >>"$tmp"
		fi
	done <"$file"
	if [[ $found -eq 0 ]]; then
		printf '%s=%s\n' "$key" "$value" >>"$tmp"
	fi
	mv "$tmp" "$file"
}

prompt_domain() {
	local domain
	read -r -p "Editor domain (e.g. edit.example.com): " domain
	domain="${domain#"${domain%%[![:space:]]*}"}"
	domain="${domain%"${domain##*[![:space:]]}"}"
	if [[ -z "$domain" || "$domain" =~ [[:space:]\"\'\\] ]]; then
		echo "Invalid domain: $domain" >&2
		exit 1
	fi
	printf '%s' "$domain"
}

umask 077
TMP_FILE="$ENV_FILE.tmp"
trap 'rm -f "$TMP_FILE" "$TMP_FILE.edit"' EXIT

if [[ ! -f "$ENV_FILE" || $OVERWRITE -eq 1 ]]; then
	if [[ -f "$ENV_FILE" && $OVERWRITE -eq 1 ]]; then
		echo "Warning: $ENV_FILE already exists." >&2
		echo "Overwriting will replace EDITOR_DB_PASSWORD, EDITOR_SECRET_KEY, and EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET" >&2
		echo "(which will break access to an existing Postgres volume and saved publishing target keys)." >&2
		read -r -p "Overwrite $ENV_FILE? [y/N]: " confirm
		if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
			echo "Aborted; $ENV_FILE was not modified."
			exit 1
		fi
	fi
	EDITOR_DOMAIN="$(prompt_domain)"

	echo "Object storage for translation artifacts:"
	echo "  1) External S3 / Cloudflare R2 (default)"
	echo "  2) Self-hosted Garage"
	read -r -p "Choose [1/2] (default 1): " STORAGE_CHOICE
	STORAGE_CHOICE="${STORAGE_CHOICE:-1}"
	if [[ "$STORAGE_CHOICE" != "1" && "$STORAGE_CHOICE" != "2" ]]; then
		echo "Invalid choice: $STORAGE_CHOICE" >&2
		exit 1
	fi

	EDITOR_DB_USER="editor"
	EDITOR_DB_NAME="editor"
	EDITOR_DB_PASSWORD="$(openssl rand -hex 24)"
	EDITOR_SECRET_KEY="$(openssl rand -hex 32)"
	EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET="$(openssl rand -hex 32)"

	if [[ "$STORAGE_CHOICE" == "2" ]]; then
		GARAGE_RPC_SECRET="$(openssl rand -hex 32)"
		GARAGE_ADMIN_TOKEN="$(openssl rand -hex 32)"
		AWS_ACCESS_KEY_ID="GK$(openssl rand -hex 12)"
		AWS_SECRET_ACCESS_KEY="$(openssl rand -hex 32)"
		STORAGE_BLOCK="COMPOSE_PROFILES=garage
FILE_STORE_NAME=default
S3_BUCKET=noveltl
S3_ENDPOINT_URL=http://garage:3900
S3_REGION=garage
S3_ADDRESSING_STYLE=path
AWS_ACCESS_KEY_ID=$AWS_ACCESS_KEY_ID
AWS_SECRET_ACCESS_KEY=$AWS_SECRET_ACCESS_KEY
GARAGE_RPC_SECRET=$GARAGE_RPC_SECRET
GARAGE_ADMIN_TOKEN=$GARAGE_ADMIN_TOKEN"
	else
		STORAGE_BLOCK="FILE_STORE_NAME=default
S3_BUCKET=noveltl
S3_ENDPOINT_URL=
S3_REGION=auto
S3_ADDRESSING_STYLE=path
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY="
	fi

	cat >"$TMP_FILE" <<EOF
EDITOR_DOMAIN=$EDITOR_DOMAIN
EDITOR_IMAGE_TAG=latest
LOG_LEVEL=INFO

EDITOR_DB_USER=$EDITOR_DB_USER
EDITOR_DB_PASSWORD=$EDITOR_DB_PASSWORD
EDITOR_DB_NAME=$EDITOR_DB_NAME
EDITOR_DB_URL=postgresql+psycopg://$EDITOR_DB_USER:$EDITOR_DB_PASSWORD@editor-db:5432/$EDITOR_DB_NAME

EDITOR_SECRET_KEY=$EDITOR_SECRET_KEY
EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET=$EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET
EDITOR_ALLOW_PRIVATE_PUBLISH_TARGETS=false

$STORAGE_BLOCK

NER_API_URL=
NER_API_KEY=

QWEN_API_KEY=
QWEN_API_URL=
OPENROUTER_API_KEY=
OPENROUTER_API_URL=https://openrouter.ai/api/v1
DEEPSEEK_API_KEY=
INCEPTION_API_KEY=
EOF

	mv "$TMP_FILE" "$ENV_FILE"
	chmod 600 "$ENV_FILE"

	echo "Created $ENV_FILE (mode 600) with generated database, auth, and encryption secrets."
	echo
	echo "Next steps:"
	if [[ "$STORAGE_CHOICE" == "1" ]]; then
		echo "  1. Fill in S3_ENDPOINT_URL, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY (for R2/S3)"
		echo "     and any LLM / NER keys in $ENV_FILE"
	else
		echo "  1. Fill in any LLM / NER keys in $ENV_FILE (Garage credentials were generated)"
	fi
	echo "  2. Deploy: $SCRIPT_DIR/deploy.sh"
	echo "  3. First boot only:"
	echo "     docker compose -f $SCRIPT_DIR/compose.yaml exec editor-backend uv run --no-sync python -m scripts.seed_languages"
	echo "     docker compose -f $SCRIPT_DIR/compose.yaml exec editor-backend uv run --no-sync python -m scripts.seed_admin"
	exit 0
fi

cp "$ENV_FILE" "$TMP_FILE"
updated=()

ensure_key() {
	local key="$1" value="$2"
	if has_nonempty_key "$TMP_FILE" "$key"; then
		return 0
	fi
	set_env_key "$TMP_FILE" "$key" "$value"
	updated+=("$key")
}

if ! has_nonempty_key "$TMP_FILE" "EDITOR_DOMAIN"; then
	ensure_key "EDITOR_DOMAIN" "$(prompt_domain)"
fi
ensure_key "EDITOR_IMAGE_TAG" "latest"
ensure_key "LOG_LEVEL" "INFO"
ensure_key "EDITOR_DB_USER" "editor"
ensure_key "EDITOR_DB_NAME" "editor"
if ! has_nonempty_key "$TMP_FILE" "EDITOR_DB_PASSWORD"; then
	ensure_key "EDITOR_DB_PASSWORD" "$(openssl rand -hex 24)"
fi
if ! has_nonempty_key "$TMP_FILE" "EDITOR_DB_URL"; then
	db_user="$(get_env_value "$TMP_FILE" "EDITOR_DB_USER")"
	db_pass="$(get_env_value "$TMP_FILE" "EDITOR_DB_PASSWORD")"
	db_name="$(get_env_value "$TMP_FILE" "EDITOR_DB_NAME")"
	ensure_key "EDITOR_DB_URL" "postgresql+psycopg://$db_user:$db_pass@editor-db:5432/$db_name"
fi
if ! has_nonempty_key "$TMP_FILE" "EDITOR_SECRET_KEY"; then
	ensure_key "EDITOR_SECRET_KEY" "$(openssl rand -hex 32)"
fi
if ! has_nonempty_key "$TMP_FILE" "EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET"; then
	ensure_key "EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET" "$(openssl rand -hex 32)"
fi
ensure_key "EDITOR_ALLOW_PRIVATE_PUBLISH_TARGETS" "false"
ensure_key "FILE_STORE_NAME" "default"
ensure_key "S3_BUCKET" "noveltl"
ensure_key "S3_ADDRESSING_STYLE" "path"

profiles="$(get_env_value "$TMP_FILE" "COMPOSE_PROFILES" || true)"
if [[ ",$profiles," == *",garage,"* ]]; then
	ensure_key "S3_ENDPOINT_URL" "http://garage:3900"
	ensure_key "S3_REGION" "garage"
	if ! has_nonempty_key "$TMP_FILE" "GARAGE_RPC_SECRET"; then
		ensure_key "GARAGE_RPC_SECRET" "$(openssl rand -hex 32)"
	fi
	if ! has_nonempty_key "$TMP_FILE" "GARAGE_ADMIN_TOKEN"; then
		ensure_key "GARAGE_ADMIN_TOKEN" "$(openssl rand -hex 32)"
	fi
	if ! has_nonempty_key "$TMP_FILE" "AWS_ACCESS_KEY_ID"; then
		ensure_key "AWS_ACCESS_KEY_ID" "GK$(openssl rand -hex 12)"
	fi
	if ! has_nonempty_key "$TMP_FILE" "AWS_SECRET_ACCESS_KEY"; then
		ensure_key "AWS_SECRET_ACCESS_KEY" "$(openssl rand -hex 32)"
	fi
else
	ensure_key "S3_REGION" "auto"
fi

if [[ ${#updated[@]} -eq 0 ]]; then
	echo "All managed variables in $ENV_FILE are already set; nothing changed."
	exit 0
fi

echo "Will fill missing keys in $ENV_FILE: ${updated[*]}"
read -r -p "Update $ENV_FILE? [Y/n]: " confirm
if [[ -n "$confirm" && "$confirm" != "y" && "$confirm" != "Y" ]]; then
	echo "Aborted; $ENV_FILE was not modified."
	exit 1
fi

mv "$TMP_FILE" "$ENV_FILE"
chmod 600 "$ENV_FILE"
echo "Updated $ENV_FILE (mode 600); filled missing keys: ${updated[*]}"
