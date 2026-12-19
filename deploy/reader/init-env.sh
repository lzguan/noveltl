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
	read -r -p "Reader domain (e.g. read.example.com): " domain
	domain="${domain#"${domain%%[![:space:]]*}"}"
	domain="${domain%"${domain##*[![:space:]]}"}"
	if [[ -z "$domain" || "$domain" =~ [[:space:]\"\'\\] ]]; then
		echo "Invalid domain: $domain" >&2
		exit 1
	fi
	printf '%s' "$domain"
}

prompt_instance_name() {
	local name
	read -r -p "Instance name [NovelTL Reader]: " name
	name="${name:-NovelTL Reader}"
	if [[ "$name" =~ [$'\r\n'] ]]; then
		echo "Invalid instance name." >&2
		exit 1
	fi
	printf '%s' "$name"
}

umask 077
TMP_FILE="$ENV_FILE.tmp"
trap 'rm -f "$TMP_FILE" "$TMP_FILE.edit"' EXIT

if [[ ! -f "$ENV_FILE" || $OVERWRITE -eq 1 ]]; then
	if [[ -f "$ENV_FILE" && $OVERWRITE -eq 1 ]]; then
		echo "Warning: $ENV_FILE already exists." >&2
		echo "Overwriting will replace READER_DB_PASSWORD, READER_ADMIN_SECRET, and READER_FEEDBACK_HASH_SALT" >&2
		echo "(which will break access to an existing Postgres volume and invalidate active admin sessions)." >&2
		read -r -p "Overwrite $ENV_FILE? [y/N]: " confirm
		if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
			echo "Aborted; $ENV_FILE was not modified."
			exit 1
		fi
	fi
	READER_DOMAIN="$(prompt_domain)"
	READER_INSTANCE_NAME="$(prompt_instance_name)"

	READER_DB_USER="reader"
	READER_DB_NAME="reader"
	READER_DB_PASSWORD="$(openssl rand -hex 24)"
	READER_ADMIN_SECRET="$(openssl rand -hex 32)"
	READER_FEEDBACK_HASH_SALT="$(openssl rand -hex 32)"

	cat >"$TMP_FILE" <<EOF
READER_DOMAIN=$READER_DOMAIN
READER_IMAGE_TAG=latest

READER_DB_USER=$READER_DB_USER
READER_DB_PASSWORD=$READER_DB_PASSWORD
READER_DB_NAME=$READER_DB_NAME
READER_DB_URL=postgresql+psycopg://$READER_DB_USER:$READER_DB_PASSWORD@reader-db:5432/$READER_DB_NAME

READER_PUBLIC_BASE_URL=https://$READER_DOMAIN
READER_INSTANCE_NAME=$READER_INSTANCE_NAME

# Optional Reader branding & mascot overrides:
# READER_SITE_NAME=
# READER_SITE_LOGO_URL=
# READER_SITE_FAVICON_URL=
# READER_MASCOT_MODULE_URL=

READER_ADMIN_SECRET=$READER_ADMIN_SECRET
READER_FEEDBACK_HASH_SALT=$READER_FEEDBACK_HASH_SALT
EOF

	mv "$TMP_FILE" "$ENV_FILE"
	chmod 600 "$ENV_FILE"

	echo "Created $ENV_FILE (mode 600) with generated database, admin JWT, and feedback salt secrets."
	echo
	echo "Next steps:"
	echo "  1. Deploy: $SCRIPT_DIR/deploy.sh"
	echo "  2. First boot only (create an admin account):"
	echo "     docker compose -f $SCRIPT_DIR/compose.yaml exec reader-backend uv run --no-sync python -m scripts.manage_admins create-admin --username admin"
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

if ! has_nonempty_key "$TMP_FILE" "READER_DOMAIN"; then
	ensure_key "READER_DOMAIN" "$(prompt_domain)"
fi
ensure_key "READER_IMAGE_TAG" "latest"
ensure_key "READER_DB_USER" "reader"
ensure_key "READER_DB_NAME" "reader"
if ! has_nonempty_key "$TMP_FILE" "READER_DB_PASSWORD"; then
	ensure_key "READER_DB_PASSWORD" "$(openssl rand -hex 24)"
fi
if ! has_nonempty_key "$TMP_FILE" "READER_DB_URL"; then
	db_user="$(get_env_value "$TMP_FILE" "READER_DB_USER")"
	db_pass="$(get_env_value "$TMP_FILE" "READER_DB_PASSWORD")"
	db_name="$(get_env_value "$TMP_FILE" "READER_DB_NAME")"
	ensure_key "READER_DB_URL" "postgresql+psycopg://$db_user:$db_pass@reader-db:5432/$db_name"
fi
if ! has_nonempty_key "$TMP_FILE" "READER_PUBLIC_BASE_URL"; then
	domain="$(get_env_value "$TMP_FILE" "READER_DOMAIN")"
	ensure_key "READER_PUBLIC_BASE_URL" "https://$domain"
fi
if ! has_nonempty_key "$TMP_FILE" "READER_INSTANCE_NAME"; then
	ensure_key "READER_INSTANCE_NAME" "$(prompt_instance_name)"
fi
if ! has_nonempty_key "$TMP_FILE" "READER_ADMIN_SECRET"; then
	ensure_key "READER_ADMIN_SECRET" "$(openssl rand -hex 32)"
fi
if ! has_nonempty_key "$TMP_FILE" "READER_FEEDBACK_HASH_SALT"; then
	ensure_key "READER_FEEDBACK_HASH_SALT" "$(openssl rand -hex 32)"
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
