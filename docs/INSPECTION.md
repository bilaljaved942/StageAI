# Upstream and environment inspection (2026-11-26)

## WorldBuilder at the pin

- Repository: https://github.com/AdamRolander/WorldBuilder, version 0.4.1 (`pyproject.toml`), commit `2852e3b6a833465455d625608c9341cc5747374c` ("Merge pull request #9 … demo-pass-1119"). The checkout matches the pin, and StageAI reads it but never changes it (`git status` is clean).
- Entry point: `main.py: process_image(image_path, output_dir="outputs", detector=None, quality="high", build_room=True, structural=True, resume=False)`. `detector` accepts `qwen`, `vlm` or `local` for the local detector, with `gemini` as the default. `--quality` is `medium` or `high`.
- Local detector: `src/local_vlm_detection.py` calls an HTTP server (`WORLDBUILDER_VLM_URL`, default `http://127.0.0.1:8765`) that is started separately from `vlm_server/server.py`. StageAI always passes `detector="qwen"` and never falls back to the cloud Gemini detector.
- Outputs: `detected_objects.json`, `segmentation_results.json`, `masks/`, `reconstruction_results.json` (`{"objects", "failed", "metadata"}`), `3d_models/layout.json` (`estimated_metric_scale`, `metric_scale_source`, …), `scene.glb`, `scene_lite.glb`, `viewer.html`.
- Layout: `src/` (detection, segmentation, reconstruction_3d, room_layout, placement, scene_assembly, scene_export, …), `webapp/` (Flask), `vlm_server/`, `integrations/` (Blender, MuJoCo, Unreal), `scripts/`, `tests/` (16 files), `docs/` (ARCHITECTURE, BENCHMARKS, HARDWARE, SETUP, TROUBLESHOOTING, USAGE).
- Licenses: the repository is MIT. `integrations/blender_worldbuilder/LICENSE` is **GPL-3.0**. Both are kept in place.
- Hardware claims checked in `docs/HARDWARE.md`: needs Linux x86-64 and NVIDIA. 24 GB "should work, untested", 32 GB tested. SAM 3D peaks at 19.2 GB allocated (22–26 GB on device). Qwen3-VL-8B uses about 21.5 GB in its own process. WSL2 is "plausible but untested". AMD, Intel and Apple Silicon cannot run stages 2–3.
- Gated checkpoints (`docs/SETUP.md`): `facebook/sam3` → `checkpoints/sam3.pt` (~3.4 GB), and SAM 3D Objects → `sam3d_objects_repo/checkpoints/hf/` (~12 GB, must contain `pipeline.yaml`).
- Upstream Python dependencies (`requirements.txt`) pin numpy 1.26.4, pillow 10.3.0 and trimesh 4.10.1, plus Flask and google-genai. These differ from the editor's numpy 2.2.5, pillow 11.2.1 and trimesh 4.6.8, so the two environments are kept separate.

## Development machine (measured)

| Item | Value |
| --- | --- |
| OS | macOS (Darwin 27.2.0), arm64, Apple M1 Pro, 32 GB unified memory |
| Python (editor) | 3.13.15, workspace-local via uv |
| NVIDIA GPU | none (`nvidia-smi` not present) |
| CUDA toolkit | not found (`nvcc` absent) |
| Free disk | ~116 GB |
| WSL | not applicable |
| PowerShell | not installed, so the Windows scripts were not executed |
| Blender | not installed, so the export was not opened in Blender |

The original brief targeted a Windows x64 PC with an RTX 3070 Ti (8 GB). That machine wasn't available here. Its 8 GB card is below the 24 GB minimum either way.

## Demo fixture

`scripts/fetch_test_scene.py` downloads the public demo photo and `scene_lite.glb` from https://adamrolander.github.io/worldbuilder-demo/. It reads `estimated_metric_scale` (2.8797 at download) from the demo viewer's embedded layout instead of hard-coding it. The photo credit on the demo is Spacejoy on Unsplash. The fixture is used only for import and tests and is never shown as the result of a new upload.

## Dependency notes

All editor pins from the brief installed unchanged on Python 3.13: fastapi 0.115.12, uvicorn 0.34.2, python-multipart 0.0.20, pillow 11.2.1, numpy 2.2.5, trimesh 4.6.8, scipy 1.15.2, requests 2.32.5, python-dotenv 1.2.4, plus pytest 8.3.5, httpx 0.28.1 and playwright 1.51.0. The full tested set is in `constraints.txt`. The upstream CPU-test extras opencv-python-headless 4.11.0.86, fast-simplification 0.1.11 and xatlas 0.0.11 also installed.
