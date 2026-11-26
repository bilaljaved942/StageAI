"""Run the real WorldBuilder pipeline in the separate inference environment.

Launched by StageAI as an argument array (never through a shell):
  <STAGEAI_WB_PYTHON> scripts/wb_worker.py --upstream <dir> --image <jpg>
                      --output <dir> --quality medium|high

It calls upstream's public entry point unchanged:
  from main import process_image
  process_image(image_path, output_dir, detector="qwen", quality=quality)

Upstream loads/offloads its models sequentially (Qwen VLM in its own server,
then SAM 3, then SAM 3D), so the editor never holds a model stack itself.
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upstream", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--quality", choices=["medium", "high"], default="medium")
    a = ap.parse_args()
    upstream = Path(a.upstream).resolve()
    if not (upstream / "main.py").is_file():
        print(f"WorldBuilder main.py not found in {upstream}", flush=True)
        return 2
    os.chdir(upstream)
    sys.path.insert(0, str(upstream))
    try:
        from main import process_image  # upstream public entry point
        process_image(str(Path(a.image).resolve()), str(Path(a.output).resolve()),
                      detector="qwen", quality=a.quality)
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush()
        return 1
    print("STAGEAI_WORKER_DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
