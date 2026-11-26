# Test results

**Run date:** 2026-11-26. **Machine:** macOS 27.2 (arm64, Apple M1 Pro), Python 3.13.15, Google Chrome via Playwright 1.51 (`channel="chrome"`, headless). The server ran with an isolated QA data folder (`STAGEAI_DATA_DIR`).

| Suite | Command | Result |
| --- | --- | --- |
| API + pipeline + AI designer | `python -m pytest` | **89 passed**, 0 failed (77 API/pipeline + 12 designer; one designer test uses the real local qwen3:8b model) |
| Browser end-to-end | `python scripts/browser_smoke.py --url …` | **50 passed**, 0 failed (`test-results/browser/report.json`, 10 screenshots, 2 exported GLBs) |
| Gizmo pointer drags | `python scripts/gizmo_smoke.py --url …` | **11 passed**, 0 failed (`test-results/gizmo/`) |
| Upstream WorldBuilder CPU tests | `pytest` inside `upstream/WorldBuilder` with the editor venv + `requirements-upstream-tests.txt` | **91 passed, 3 skipped, 1 file excluded** (`test-results/upstream-pytest.xml`) |
| Clean-copy setup + launch (macOS) | `./setup.sh` then `./launch.sh --no-browser --port 5192` in an empty copy | Passed: local Python installed into `tools/`, upstream cloned at the pin, Three.js vendored, `/api/health`, `/` and `/vendor/three.module.js` returned 200 |

The `test-results/` folder is git-ignored. Re-run the commands to regenerate it.

## Acceptance coverage

| # | Requirement | Covered by | Status |
| --- | --- | --- | --- |
| 1 | Setup and local launch | clean-copy `setup.sh` / `launch.sh` run | ✅ macOS. ⚠️ `setup.ps1` / `launch.ps1` / `launch.cmd` **not executed** (no Windows or PowerShell available) |
| 2 | JPG/JPEG/PNG/WebP accepted; invalid, renamed, truncated, oversized and unsafe files rejected | `test_accepted_formats…`, `test_rejected_uploads[gif, renamed, truncated, too_small, empty, garbage, bomb (36 MP), too_big (25 MB+)]` | ✅ |
| 3 | Original kept byte-for-byte; rotate/crop order; reopen original after reload | byte comparison in upload and guided tests, `test_exif_rotation_crop_order` (EXIF 6 + 90° + crop with coloured quadrants), browser "original photo reopened with saved corners" | ✅ |
| 4 | Convex ordered corners; homography orientation | `test_corner_validation` (bow-tie, mirrored, concave, tiny, outside, NaN), `test_homography_orientation` (four distinct colour quadrants map to back-left/back-right/front-right/front-left) | ✅ |
| 5 | Guided processing of a real room photo | `test_guided_processing_real_photo` and the browser run use the WorldBuilder demo living-room photo. Result: 768² floor texture, separate Floor / 4 Walls / Ceiling meshes, guided provenance, **0 invented objects** | ✅ |
| 6 | Background jobs, durable status, restart, bounded queue | `test_job_queue_bounds_and_recovery` (queue limit → `QueueFull`, same project → `JobBusy`, `job.json` durable, restart → `interrupted`) | ✅ |
| 7 | Real-hardware preflight; failure classification | **Real:** preflight on this Mac returns 409 listing `unsupported_platform`, `no_nvidia_gpu`, `missing_environment`, `missing_weights`. **Real/induced:** `wb_worker.py` ran upstream `process_image`, which failed at stage 1 because no VLM server was running → `vlm_failed`, scene unchanged. **Induced with stub interpreters:** timeout kill, exit 0 without GLB → `missing_meshes`. **Mocked (log text only):** `gpu_oom`, `missing_weights`, `missing_dependency`, `no_nvidia_gpu`, generic | ✅ (GPU OOM was never actually triggered) |
| 8 | Real WorldBuilder inference on compatible hardware | — | ❌ **Unverified.** No compatible hardware. The success path was exercised only with a stub interpreter that copies the real demo `scene_lite.glb` + scale (`test_worldbuilder_success_path_with_recorded_outputs`). That is **not** inference |
| 9 | Library assets, click select, **real pointer drag of handles**, numeric transforms, resize, rotate, delete, duplicate, undo/redo, room clamping | browser run (numbers, Ctrl+D, Del, Ctrl+Z, Ctrl+Y, click-pick, clamp, oversize warning) + `gizmo_smoke.py` (translate arrow, rotate ring and scale handle dragged with the mouse; 10 cm / 15° snapping; wall clamp; one undo step per drag) | ✅ |
| 10 | Camera, view and visibility controls; saved camera | browser: orthographic top view, zoom buttons and + key, walk mode (W moved 1.1 m; arrow keys and left-drag turn), Esc exit, wireframe, wall switch, camera position restored after reload | ✅ |
| 11 | Save/reload and portable round trip with meshes, textures, photos | browser reload check; `test_bundle_round_trip…` (guided project with original photo + floor texture; imported 43-mesh project, asset bytes identical) | ✅ |
| 12 | Genuine WorldBuilder GLB import | `test_import_worldbuilder_glb` + browser: demo `scene_lite.glb` at scale 2.8797 → 43 independent objects, 43 textured meshes rendered, 6 room surfaces classified as structure, room 5.88 × 6.13 × 2.60 m, bottom-centre pivots | ✅ |
| 13 | Export → independent reader | browser exports re-read with trimesh: names (`Main sofa`, `Floor`, `Wall back`, `Sofa`…), embedded textures (1 guided, 43 imported), metric extents, no grid/gizmo/selection helpers, ceiling kept even when hidden in the view, edited sofa present | ✅ |
| 14 | Invalid meshes, non-finite state, missing assets, external URIs, bad archives | `test_invalid_glb_rejected` (12 cases), `test_invalid_scene_rejected` (9), `test_invalid_bundles_rejected` (9), `test_asset_paths_are_contained`, `test_cross_origin_mutations_rejected` | ✅ |
| 15 | No unhandled JS errors | browser and gizmo runs record console errors and page errors: none | ✅ |
| + | AI furniture designer (added feature) | `test_designer.py`: mocked model answers check unit conversion, colour names, limits, grounding/centring of free-form parts, prompt-word checks, and that a change request keeps earlier choices. Plus an unavailable-model error and library/scene round trip. **Real:** `test_real_local_model` (qwen3:8b: "white dresser with 6 drawers" → cabinet, 6 drawers) and the browser run (round oak table for 4 → preview → "make it darker" → saved to My designs → added to the room, and it stays round) | ✅ |
| 16 | Upstream preserved; upstream CPU tests | `test_upstream_checkout_preserved` (MIT + GPL-3.0 licenses, pinned commit, `process_image` present); upstream `git status` clean; upstream tests as below | ✅ |

### Upstream test exclusions (not modified, just not runnable here)

- `tests/test_segmentation_helpers.py`: collection error, needs `torch` (GPU stack, deliberately not in the editor environment).
- Skipped by upstream's own `importorskip`: `test_geometry.py` (pytorch3d), `test_job_progress.py` (flask), `test_exports.py` MuJoCo case (mujoco).

## Not verified

- **Full WorldBuilder GPU inference** (requirement 8): no Linux NVIDIA ≥ 24 GB machine was available.
- **Windows scripts** and native-Windows behaviour: written but not run.
- **Blender:** not installed here. Exports were validated with trimesh and the server's GLB checks, not by opening them in Blender.
- A **real GPU out-of-memory** error: classification is tested on log text only.
