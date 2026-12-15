#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT_DIR"

echo "==> Preparing persisted CLI config volumes..."
mkdir -p \
  /home/vscode/.claude \
  /home/vscode/.codex \
  /home/vscode/.local/share/opencode \
  /home/vscode/.pi/agent \
  /home/vscode/.gemini \
  /home/vscode/.config/gh

sudo chown -R vscode:vscode \
  /home/vscode/.claude \
  /home/vscode/.codex \
  /home/vscode/.local/share/opencode \
  /home/vscode/.pi \
  /home/vscode/.gemini \
  /home/vscode/.config/gh

echo "==> Preparing workspace virtualenv and node_modules directories..."
sudo mkdir -p \
  editor-backend/.venv \
  editor-frontend/node_modules \
  reader-backend/.venv \
  reader-frontend/node_modules \
  ner/.venv \
  e2e/node_modules

sudo chown -R vscode:vscode \
  editor-backend/.venv \
  editor-frontend/node_modules \
  reader-backend/.venv \
  reader-frontend/node_modules \
  ner/.venv \
  e2e/node_modules

echo "==> Syncing Python environments..."
uv --directory editor-backend sync --all-groups
uv --directory reader-backend sync
uv --directory ner sync --no-group ml

echo "==> Installing Node dependencies..."
pnpm --dir editor-frontend install --prefer-offline --frozen-lockfile
pnpm --dir reader-frontend install --prefer-offline --frozen-lockfile
pnpm --dir e2e install --prefer-offline --frozen-lockfile

echo ""
echo "Devcontainer setup complete."
echo "Next: run ./scripts/bootstrap.sh in a terminal to migrate DBs, seed data, and configure optional API keys."
