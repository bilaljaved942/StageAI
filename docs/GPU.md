# Full WorldBuilder AI: hardware, models, setup

StageAI calls upstream WorldBuilder **0.4.1 at commit `2852e3b6a833465455d625608c9341cc5747374c`**, which setup checks out in `upstream/WorldBuilder`. StageAI only reads that source. It is never modified.

## What actually runs

Upstream's public entry point is called unchanged by `scripts/wb_worker.py`:

```python
from main import process_image
process_image(image_path, output_dir, detector="qwen", quality=quality)   # quality: medium | high
```

The chain, confirmed in `main.py` and `docs/ARCHITECTURE.md` at the pinned commit:

1. **Qwen3-VL (local VLM server)** lists object types → `detected_objects.json`
2. **SAM 3** masks every instance plus floor, wall, ceiling and window → `segmentation_results.json`, `masks/`
3. **SAM 3D Objects** (sharing a MoGe point map) reconstructs a posed mesh per object → `reconstruction_results.json`, `3d_models/`
4. **WorldBuilder's CPU stages** fit the room, optimize placement and support, texture, and export → `3d_models/layout.json`, `scene.glb`, `scene_lite.glb`

SAM 3D Objects alone does not reconstruct a room. StageAI relies on upstream's room fitting, placement, export and sequential GPU loading, and keeps no model stack of its own.

StageAI shows progress only when these files actually appear. It does not animate fake progress. A job finishes only after a real `scene_lite.glb` (or `scene.glb`) exists. That file is imported with `estimated_metric_scale` from `3d_models/layout.json`. Objects listed under `failed` in `reconstruction_results.json` are reported in the scene notes. The time limit is 2 hours (`STAGEAI_WB_TIMEOUT`), after which the worker process group is killed. If a job fails, the previously saved scene stays unchanged. The full output is kept in `data/<id>/worldbuilder/`, with the log in `data/<id>/pipeline.log`.

## Requirements (from upstream docs/HARDWARE.md and docs/SETUP.md at the pin)

| Need | Detail |
| --- | --- |
| OS | **Linux x86-64**. Native Windows is not supported upstream, WSL2 is *untested upstream* and adds no VRAM, and macOS / Apple Silicon cannot run SAM 3 or SAM 3D (CUDA-only: spconv, kaolin, gsplat, pytorch3d CUDA ops). |
| GPU | **NVIDIA, ≥ 24 GB VRAM** (32 GB tested). SAM 3D allocates about 19.2–20.2 GB. Qwen3-VL-8B uses about 21 GB in its own process, then is parked in RAM. 16 GB cards don't fit. |
| RAM | 48 GB practical minimum, 64 GB comfortable |
| Disk | About 60 GB: ~15 GB checkpoints, ~18 GB VLM cache, 0.8–4 GB per scene |
| Python | Separate upstream environments (Python 3.11 at the pin), **not** StageAI's `.venv` |
| Gated weights | `facebook/sam3` → `checkpoints/sam3.pt`. SAM 3D Objects → `sam3d_objects_repo/checkpoints/hf/pipeline.yaml`. Both are gated on Hugging Face, so request access first (`hf auth login`). |
| Downloads on first use | Qwen3-VL weights (Hugging Face cache), MoGe-2 for metric scale |

The 8 GB RTX 3070 Ti in the original brief **cannot** run stages 2 and 3. StageAI's preflight reports `insufficient_vram` on that card and refuses to start, so it won't download ~30 GB of weights that cannot fit.

## Setting it up on a compatible Linux PC

1. Follow upstream `upstream/WorldBuilder/docs/SETUP.md` exactly: the conda environments, torch with CUDA, sam3, sam3d_objects, pytorch3d and kaolin, plus the two gated checkpoints.
2. Start the local VLM server in its own terminal: `conda activate worldbuilder-vlm && python vlm_server/server.py`. The default URL is `http://127.0.0.1:8765`.
3. In StageAI's `.env`:
   ```
   STAGEAI_WB_PYTHON=/path/to/envs/worldbuilder-main/bin/python
   WORLDBUILDER_VLM_URL=http://127.0.0.1:8765
   ```
4. Restart StageAI and open the hardware panel (bottom-left). *Full WorldBuilder AI* should say *ready*. When you start a job, preflight also checks that torch sees CUDA in that interpreter and that the VLM answers `/health`.

## Error codes

| Code | Meaning |
| --- | --- |
| `unsupported_platform` | Not Linux x86-64 |
| `no_nvidia_gpu` / `insufficient_vram` | No NVIDIA GPU, or less than 24 GB |
| `missing_environment` | `STAGEAI_WB_PYTHON` is unset or wrong |
| `missing_upstream` | No `upstream/WorldBuilder/main.py` |
| `missing_weights` | Checkpoints are absent |
| `missing_dependency` | Import errors, or torch without CUDA, in the inference environment |
| `vlm_failed` | Qwen server unreachable or failing |
| `gpu_oom` | CUDA out of memory |
| `timeout` | Over the time limit; the worker was killed |
| `missing_meshes` | No scene GLB produced |
| `invalid_scale` | `estimated_metric_scale` missing or invalid |
| `inference_failed` | Anything else; see `pipeline.log` |
| `interrupted` | The app restarted during the job |

## Alternative for smaller machines

Run WorldBuilder on a rented 24 GB+ Linux GPU. Copy back `scene_lite.glb` and the `estimated_metric_scale` value from `3d_models/layout.json`, then use **Import 3D scene** with that scale.

## Status in this build

Real inference was **not** run: the development machine is macOS arm64 with no NVIDIA GPU. These parts were tested instead (see TEST_RESULTS.md):

- Preflight against the real hardware.
- A real subprocess through `wb_worker.py` into upstream `process_image`, which failed for real at stage 1 because no VLM server was running.
- Timeout kill and "no GLB" handling, using stub interpreters.
- The success/import path, using the real demo `scene_lite.glb` copied in by a stub interpreter. That stub **is not inference**.
