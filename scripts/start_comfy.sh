#!/usr/bin/env bash
# Start the local ComfyUI server (Apple Silicon GPU via MPS) on http://127.0.0.1:8188
set -euo pipefail
cd "$(dirname "$0")/../comfyui"
# --force-fp16 halves memory use and speeds things up on Apple GPUs
exec .venv/bin/python main.py --listen 127.0.0.1 --port 8188 --force-fp16 "$@"
