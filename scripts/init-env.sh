#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ "${1:-}" == "--root" ]]; then
  if [[ -z "${2:-}" ]]; then
    echo "Usage: $0 [--root DIR]" >&2
    exit 2
  fi
  ROOT_DIR="$2"
elif [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage: scripts/init-env.sh [--root DIR]

Create missing .env, .env.editor, .env.reader, and .env.ner files from their
.example templates with local development defaults and freshly generated
secrets. Existing files are never overwritten.
EOF
  exit 0
fi

rand_hex() {
  local bytes="$1"
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$bytes"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c "import secrets; print(secrets.token_hex($bytes))"
  else
    od -An -tx1 -N "$bytes" /dev/urandom | tr -d ' \n'
    echo
  fi
}

read_env_value() {
  local file="$1"
  local key="$2"
  if [[ ! -f "$file" ]]; then
    return 0
  fi
  awk -F= -v k="$key" '$1 == k { sub(/^[^=]*=/, ""); print; exit }' "$file"
}

set_env_value() {
  local file="$1"
  local key="$2"
  local value="$3"
  local tmp="${file}.tmp.$$"
  awk -v k="$key" -v v="$value" '
    BEGIN { updated = 0 }
    $0 ~ "^" k "=" {
      print k "=" v
      updated = 1
      next
    }
    { print }
    END {
      if (!updated) {
        print k "=" v
      }
    }
  ' "$file" > "$tmp"
  mv "$tmp" "$file"
}

created_any=0

# Keep NER_API_KEY synchronized if either file already defines it.
shared_ner_api_key="$(read_env_value "${ROOT_DIR}/.env.editor" "NER_API_KEY")"
if [[ -z "$shared_ner_api_key" ]]; then
  shared_ner_api_key="$(read_env_value "${ROOT_DIR}/.env.ner" "NER_API_KEY")"
fi
if [[ -z "$shared_ner_api_key" ]]; then
  shared_ner_api_key="$(rand_hex 32)"
fi

if [[ ! -f "${ROOT_DIR}/.env" ]]; then
  cp "${ROOT_DIR}/.env.example" "${ROOT_DIR}/.env"
  echo "Created .env"
  created_any=1
fi

if [[ ! -f "${ROOT_DIR}/.env.editor" ]]; then
  cp "${ROOT_DIR}/.env.editor.example" "${ROOT_DIR}/.env.editor"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_DB_USER" "editor"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_DB_PASSWORD" "editor"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_DB_NAME" "editor"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_DB_URL" "postgresql+psycopg://editor:editor@editor-db:5432/editor"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_TEST_DB_USER" "editor_test"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_TEST_DB_PASSWORD" "editor_test"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_TEST_DB_NAME" "editor_test"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_TEST_DB_URL" "postgresql+psycopg://editor_test:editor_test@editor-test-db:5432/editor_test"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_SECRET_KEY" "$(rand_hex 32)"
  set_env_value "${ROOT_DIR}/.env.editor" "EDITOR_PUBLISH_KEY_ENCRYPTION_SECRET" "$(rand_hex 32)"
  set_env_value "${ROOT_DIR}/.env.editor" "NER_API_KEY" "$shared_ner_api_key"
  set_env_value "${ROOT_DIR}/.env.editor" "GARAGE_RPC_SECRET" "$(rand_hex 32)"
  set_env_value "${ROOT_DIR}/.env.editor" "GARAGE_ADMIN_TOKEN" "$(rand_hex 32)"
  set_env_value "${ROOT_DIR}/.env.editor" "AWS_ACCESS_KEY_ID" "GK$(rand_hex 16)"
  set_env_value "${ROOT_DIR}/.env.editor" "AWS_SECRET_ACCESS_KEY" "$(rand_hex 32)"
  echo "Created .env.editor (local DB defaults + generated secrets)"
  created_any=1
fi

if [[ ! -f "${ROOT_DIR}/.env.reader" ]]; then
  cp "${ROOT_DIR}/.env.reader.example" "${ROOT_DIR}/.env.reader"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_DB_USER" "reader"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_DB_PASSWORD" "reader"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_DB_NAME" "reader"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_DB_URL" "postgresql+psycopg://reader:reader@reader-db:5432/reader"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_TEST_DB_USER" "reader_test"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_TEST_DB_PASSWORD" "reader_test"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_TEST_DB_NAME" "reader_test"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_TEST_DB_URL" "postgresql+psycopg://reader_test:reader_test@reader-test-db:5432/reader_test"
  set_env_value "${ROOT_DIR}/.env.reader" "READER_ADMIN_SECRET" "$(rand_hex 32)"
  echo "Created .env.reader (local DB defaults + generated secrets)"
  created_any=1
fi

if [[ ! -f "${ROOT_DIR}/.env.ner" ]]; then
  cp "${ROOT_DIR}/.env.ner.example" "${ROOT_DIR}/.env.ner"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_DB_USER" "ner"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_DB_PASSWORD" "ner"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_DB_NAME" "ner"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_DB_URL" "postgresql+psycopg://ner:ner@ner-db:5432/ner"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_TEST_DB_USER" "ner_test"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_TEST_DB_PASSWORD" "ner_test"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_TEST_DB_NAME" "ner_test"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_TEST_DB_URL" "postgresql+psycopg://ner_test:ner_test@ner-test-db:5432/ner_test"
  set_env_value "${ROOT_DIR}/.env.ner" "NER_API_KEY" "$shared_ner_api_key"
  echo "Created .env.ner (local DB defaults + shared NER_API_KEY)"
  created_any=1
fi

if [[ "$created_any" -eq 0 ]]; then
  echo "All .env files already exist; nothing to initialize."
fi
