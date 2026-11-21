#!/usr/bin/env bash
# One-time setup: install ComfyUI into ./comfyui and download the 3 models StageAI uses (~9 GB).
# Safe to re-run: skips what is already there and resumes interrupted downloads.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ ! -d comfyui ]; then
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git comfyui
fi
cd comfyui
if [ ! -x .venv/bin/python ]; then
  uv venv --python 3.11 .venv
  uv pip install --python .venv/bin/python -r requirements.txt
fi

download() {  # url  target
  local url="$1" out="$2"
  mkdir -p "$(dirname "$out")"
  echo "-> $out"
  for i in 1 2 3 4 5; do
    curl -L --fail -C - -o "$out" "$url" && return 0
    echo "   download interrupted, retrying ($i)..." && sleep 5
  done
  echo "Failed to download $url" && exit 1
}

HF=https://huggingface.co
download "$HF/SG161222/RealVisXL_V5.0/resolve/main/RealVisXL_V5.0_fp16.safetensors" \
         models/checkpoints/RealVisXL_V5.0_fp16.safetensors
download "$HF/xinsir/controlnet-union-sdxl-1.0/resolve/main/diffusion_pytorch_model_promax.safetensors" \
         models/controlnet/controlnet-union-sdxl-promax.safetensors
download "$HF/ByteDance/SDXL-Lightning/resolve/main/sdxl_lightning_8step_lora.safetensors" \
         models/loras/sdxl_lightning_8step_lora.safetensors

echo "ComfyUI ready. Start it with: ./scripts/start_comfy.sh"
