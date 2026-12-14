#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
Usage: scripts/bootstrap.sh [OPTIONS]

Run database migrations, seed initial data, and optionally configure admin
accounts and external API keys for local development.

Action flags (if any are given, only those steps run; otherwise all run):
  -m, --migrate           Run Alembic migrations (editor, reader, ner)
  -l, --languages         Seed default languages in editor-db (idempotent)
  -e, --editor-admin      Create an editor admin user
  -r, --reader-admin      Create a reader admin user
  -k, --api-keys          Configure blank optional external API keys

Skip & mode flags:
      --skip-migrate        Skip database migrations
      --skip-languages      Skip language seeding
      --skip-editor-admin   Skip editor admin prompt
      --skip-reader-admin   Skip reader admin prompt
      --skip-api-keys       Skip external API keys prompt
  -n, --non-interactive     Do not prompt (skips interactive steps)
  -h, --help                Show this help message

Examples:
  ./scripts/bootstrap.sh              # Full interactive setup
  ./scripts/bootstrap.sh -mln         # Non-interactive migrate + seed languages
  ./scripts/bootstrap.sh -k           # Fill blank LLM/HF API keys only
  ./scripts/bootstrap.sh -e           # Create an editor admin user only
EOF
}

# Expand combined short flags like -mln into -m -l -n.
args=()
for arg in "$@"; do
  if [[ "$arg" =~ ^-[a-zA-Z]{2,}$ ]]; then
    rest="${arg#-}"
    while [[ -n "$rest" ]]; do
      args+=("-${rest:0:1}")
      rest="${rest:1}"
    done
  else
    args+=("$arg")
  fi
done

explicit_selection=0
sel_migrate=0
sel_languages=0
sel_editor_admin=0
sel_reader_admin=0
sel_api_keys=0

skip_migrate=0
skip_languages=0
skip_editor_admin=0
skip_reader_admin=0
skip_api_keys=0
non_interactive=0

for arg in "${args[@]}"; do
  case "$arg" in
    -m|--migrate)
      explicit_selection=1
      sel_migrate=1
      ;;
    -l|--languages)
      explicit_selection=1
      sel_languages=1
      ;;
    -e|--editor-admin)
      explicit_selection=1
      sel_editor_admin=1
      ;;
    -r|--reader-admin)
      explicit_selection=1
      sel_reader_admin=1
      ;;
    -k|--api-keys)
      explicit_selection=1
      sel_api_keys=1
      ;;
    --skip-migrate)
      skip_migrate=1
      ;;
    --skip-languages)
      skip_languages=1
      ;;
    --skip-editor-admin)
      skip_editor_admin=1
      ;;
    --skip-reader-admin)
      skip_reader_admin=1
      ;;
    --skip-api-keys)
      skip_api_keys=1
      ;;
    -n|--non-interactive)
      non_interactive=1
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Run '$0 --help' for usage." >&2
      exit 2
      ;;
  esac
done

if [[ "$explicit_selection" -eq 0 ]]; then
  run_migrate=1
  run_languages=1
  run_editor_admin=1
  run_reader_admin=1
  run_api_keys=1
else
  run_migrate="$sel_migrate"
  run_languages="$sel_languages"
  run_editor_admin="$sel_editor_admin"
  run_reader_admin="$sel_reader_admin"
  run_api_keys="$sel_api_keys"
fi

[[ "$skip_migrate" -eq 1 ]] && run_migrate=0
[[ "$skip_languages" -eq 1 ]] && run_languages=0
[[ "$skip_editor_admin" -eq 1 ]] && run_editor_admin=0
[[ "$skip_reader_admin" -eq 1 ]] && run_reader_admin=0
[[ "$skip_api_keys" -eq 1 ]] && run_api_keys=0

if [[ ! -t 0 ]]; then
  non_interactive=1
fi

confirm() {
  local prompt="$1"
  local default="${2:-n}"
  if [[ "$non_interactive" -eq 1 ]]; then
    return 1
  fi
  local suffix="[y/N]"
  [[ "$default" == "y" ]] && suffix="[Y/n]"
  local reply=""
  read -r -p "${prompt} ${suffix} " reply
  reply="${reply:-$default}"
  [[ "$reply" =~ ^[Yy]$ ]]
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

# Ensure .env files exist before doing anything.
bash "${SCRIPT_DIR}/init-env.sh"

env_updated=0

if [[ "$run_migrate" -eq 1 ]]; then
  echo ""
  echo "==> Running database migrations..."
  echo "  -> editor-backend"
  uv --directory editor-backend run --no-sync alembic upgrade head

  if [[ -d reader-backend/.venv ]]; then
    echo "  -> reader-backend"
    if ! uv --directory reader-backend run --no-sync alembic upgrade head; then
      echo "  ! Warning: reader-backend migration failed (is reader-db running?)." >&2
    fi
  else
    echo "  -> reader-backend (skipped: .venv not synced)"
  fi

  if [[ -d ner/.venv ]]; then
    echo "  -> ner"
    if ! uv --directory ner run --no-sync alembic upgrade head; then
      echo "  ! Warning: ner migration failed (is ner-db running?)." >&2
    fi
  else
    echo "  -> ner (skipped: .venv not synced)"
  fi
fi

if [[ "$run_languages" -eq 1 ]]; then
  echo ""
  echo "==> Seeding default languages in editor-db..."
  uv --directory editor-backend run --no-sync python -m scripts.seed_languages
fi

if [[ "$run_editor_admin" -eq 1 ]]; then
  if [[ "$non_interactive" -eq 1 ]]; then
    echo ""
    echo "==> Skipping editor admin creation (non-interactive mode)."
  else
    echo ""
    existing_admins="$(
      uv --directory editor-backend run --no-sync python -c \
        "from sqlalchemy import func, select; from src.auth.constants import UserType; from src.auth.models import User; from src.database import SessionLocal
with SessionLocal() as db:
    print(db.scalar(select(func.count()).select_from(User).where(User.user_type == UserType.ADMIN)) or 0)" \
        2>/dev/null || echo "0"
    )"
    do_create=0
    if [[ "$explicit_selection" -eq 1 ]]; then
      do_create=1
    elif [[ "$existing_admins" -eq 0 ]]; then
      confirm "No editor admin user found. Create one now?" "y" && do_create=1 || true
    else
      confirm "Editor already has ${existing_admins} admin user(s). Create another?" "n" && do_create=1 || true
    fi
    if [[ "$do_create" -eq 1 ]]; then
      uv --directory editor-backend run --no-sync python -m scripts.seed_admin
    fi
  fi
fi

if [[ "$run_reader_admin" -eq 1 ]]; then
  if [[ "$non_interactive" -eq 1 ]]; then
    echo ""
    echo "==> Skipping reader admin creation (non-interactive mode)."
  elif [[ ! -d reader-backend/.venv ]]; then
    echo ""
    echo "==> Skipping reader admin creation (reader-backend/.venv not synced)."
  else
    echo ""
    do_create=0
    if [[ "$explicit_selection" -eq 1 ]]; then
      do_create=1
    else
      confirm "Create a reader admin account?" "n" && do_create=1 || true
    fi
    if [[ "$do_create" -eq 1 ]]; then
      read -r -p "Enter reader admin username: " reader_username
      if [[ -n "$reader_username" ]]; then
        uv --directory reader-backend run --no-sync python scripts/manage_admins.py create-admin --username "$reader_username"
      else
        echo "Skipped (empty username)."
      fi
    fi
  fi
fi

if [[ "$run_api_keys" -eq 1 ]]; then
  if [[ "$non_interactive" -eq 1 ]]; then
    echo ""
    echo "==> Skipping external API key configuration (non-interactive mode)."
  else
    echo ""
    api_fields=(
      ".env.editor:DEEPSEEK_API_KEY:secret"
      ".env.editor:QWEN_API_KEY:secret"
      ".env.editor:QWEN_API_URL:plain"
      ".env.editor:OPENROUTER_API_KEY:secret"
      ".env.editor:INCEPTION_API_KEY:secret"
      ".env.ner:HF_TOKEN:secret"
    )
    blank_fields=()
    for spec in "${api_fields[@]}"; do
      IFS=':' read -r file key mode <<< "$spec"
      val="$(read_env_value "${ROOT_DIR}/${file}" "$key")"
      if [[ -z "$val" ]]; then
        blank_fields+=("$spec")
      fi
    done

    if [[ "${#blank_fields[@]}" -eq 0 ]]; then
      echo "==> All optional external API keys are already configured."
    else
      do_keys=0
      if [[ "$explicit_selection" -eq 1 ]]; then
        do_keys=1
      else
        confirm "Configure blank optional external API keys (${#blank_fields[@]} unset)?" "n" && do_keys=1 || true
      fi
      if [[ "$do_keys" -eq 1 ]]; then
        echo "Press Enter to skip any key."
        for spec in "${blank_fields[@]}"; do
          IFS=':' read -r file key mode <<< "$spec"
          val=""
          if [[ "$mode" == "secret" ]]; then
            read -r -s -p "  ${key} (${file}): " val
            echo ""
          else
            read -r -p "  ${key} (${file}): " val
          fi
          if [[ -n "$val" ]]; then
            set_env_value "${ROOT_DIR}/${file}" "$key" "$val"
            env_updated=1
          fi
        done
      fi
    fi
  fi
fi

echo ""
if [[ "$env_updated" -eq 1 ]]; then
  echo "Updated .env file(s). Restart affected Compose services (e.g. 'docker compose up -d') so workers pick up new keys."
fi
echo "Bootstrap complete."
