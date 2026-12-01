#!/usr/bin/env bash
# StageAI setup for macOS / Linux (idempotent).   ./setup.sh [--dev] [--ai]
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"
WB_COMMIT=2852e3b6a833465455d625608c9341cc5747374c
WB_REPO=https://github.com/AdamRolander/WorldBuilder.git
DEV=0; AI=0
for a in "$@"; do case "$a" in --dev) DEV=1 ;; --ai) AI=1 ;; esac; done
command -v git >/dev/null || { echo "Git is required."; exit 1; }
UV="$(command -v uv || true)"
if [ -z "$UV" ]; then
  UV="$ROOT/tools/uv/uv"
  if [ ! -x "$UV" ]; then
    echo "==> Installing uv into tools/uv (no PATH changes)"
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$ROOT/tools/uv" UV_NO_MODIFY_PATH=1 sh
  fi
fi
export UV_PYTHON_INSTALL_DIR="$ROOT/tools/python"
[ -x .venv/bin/python ] || { echo "==> Creating .venv (Python 3.13)"; "$UV" venv .venv --python 3.13; }
echo "==> Installing dependencies"
if [ $DEV = 1 ]; then
  "$UV" pip install --python .venv/bin/python -r requirements-dev.txt -r requirements-upstream-tests.txt -c constraints.txt
else
  "$UV" pip install --python .venv/bin/python -r requirements.txt -c constraints.txt
fi
if [ $AI = 1 ]; then
  echo "==> Installing the AI room models' libraries (torch, transformers, MoGe)"
  "$UV" pip install --python .venv/bin/python -r requirements-photo3d.txt
  # MoGe itself without its extras (gradio, CUDA-only kernels that don't build on macOS)
  "$UV" pip install --python .venv/bin/python --no-deps "git+https://github.com/microsoft/MoGe.git"
fi
WB="$ROOT/upstream/WorldBuilder"
if [ ! -d "$WB/.git" ]; then
  echo "==> Cloning WorldBuilder @ ${WB_COMMIT:0:10}"
  mkdir -p upstream && git clone --quiet "$WB_REPO" "$WB"
fi
if [ "$(git -C "$WB" rev-parse HEAD)" != "$WB_COMMIT" ]; then
  if [ -n "$(git -C "$WB" status --porcelain)" ]; then echo "warning: upstream has local changes; not switching commits"
  else git -C "$WB" fetch --quiet origin && git -C "$WB" checkout --quiet "$WB_COMMIT"; fi
fi
echo "==> Vendoring Three.js r160"
.venv/bin/python scripts/fetch_assets.py
echo "==> Downloading ready-made furniture models (Poly Haven, CC0, about 100 MB; skips ones you have)"
.venv/bin/python scripts/fetch_models.py || echo "warning: some models did not download; run scripts/fetch_models.py again later"
if [ $DEV = 1 ]; then .venv/bin/python scripts/fetch_test_scene.py; fi
[ -f .env ] || cp .env.example .env
echo; echo "Setup complete. Start StageAI with:  ./launch.sh"
