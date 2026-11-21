#!/usr/bin/env bash
# Start the whole app:
#   PostgreSQL (Docker, :5433) -> migrations -> ComfyUI (:8188) -> API (:8000) -> AI worker -> website (:3000)
# Open http://localhost:3000 . Ctrl+C stops everything except the database container.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p outputs/logs
trap 'kill 0' EXIT

docker compose up -d --wait db
.venv/bin/alembic upgrade head

if ! curl -s 127.0.0.1:8188 >/dev/null; then
  ./scripts/start_comfy.sh > outputs/logs/comfy.log 2>&1 &
fi
.venv/bin/uvicorn stageai.api.main:app --host 127.0.0.1 --port 8000 > outputs/logs/api.log 2>&1 &
.venv/bin/python -m stageai.worker > outputs/logs/worker.log 2>&1 &
(cd web && npm run dev -- --port 3000) > outputs/logs/web.log 2>&1 &

echo "Starting... open http://localhost:3000   (logs: outputs/logs/)"
wait
