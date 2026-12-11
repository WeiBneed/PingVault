#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -f ".env" ]; then
  cp ".env.example" ".env"
  echo "[PingVault] Created .env from .env.example"
fi

PYTHON_BIN="python3"
if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
elif [ -x "$ROOT_DIR/backend/.venv/bin/python" ]; then
  PYTHON_BIN="$ROOT_DIR/backend/.venv/bin/python"
fi

export PINGVAULT_DATA_DIR="$ROOT_DIR/data"

echo "[PingVault] Running database migrations (alembic upgrade head)..."
(cd "$ROOT_DIR/backend" && "$PYTHON_BIN" -m alembic upgrade head)

echo "[PingVault] Starting FastAPI backend on http://127.0.0.1:8000 ..."
(cd "$ROOT_DIR/backend" && "$PYTHON_BIN" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000) &
BACKEND_PID=$!

cleanup() {
  echo "[PingVault] Stopping FastAPI backend..."
  kill "$BACKEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "[PingVault] Starting Vite frontend on http://127.0.0.1:5173 ..."
cd "$ROOT_DIR/frontend"
npm run dev
