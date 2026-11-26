#!/usr/bin/env bash
# Start StageAI (Ctrl+C to stop).   ./launch.sh [--no-browser] [--port 5175]
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Run ./setup.sh first."; exit 1; }
exec .venv/bin/python scripts/serve.py "$@"
