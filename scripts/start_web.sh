#!/usr/bin/env bash
# Start everything for the web app: ComfyUI (8188) + Python API (8000) + Next.js site (3000).
# Open http://localhost:3000 . Ctrl+C stops all three.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/outputs/logs"
trap 'kill 0' EXIT

if ! curl -s 127.0.0.1:8188 >/dev/null; then
  "$ROOT/scripts/start_comfy.sh" > "$ROOT/outputs/logs/comfy.log" 2>&1 &
fi
(cd "$ROOT" && .venv/bin/uvicorn stageai.api.server:app --host 127.0.0.1 --port 8000) > "$ROOT/outputs/logs/api.log" 2>&1 &
(cd "$ROOT/web" && npm run dev -- --port 3000) > "$ROOT/outputs/logs/web.log" 2>&1 &

echo "Starting... open http://localhost:3000 (logs in outputs/logs/)"
wait
