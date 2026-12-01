# StageAI: room photo to editable 3D room

StageAI is a local, desktop-first browser studio for this workflow:

**room photo → editable 3D room layout → arrange furniture → save project → export GLB**

It runs on `127.0.0.1` with no cloud service, no API key and no account. The editor works offline after setup.

| Workflow | What it does | Where it runs |
| --- | --- | --- |
| **AI room from a photo** | For a photo of an **empty** room. MoGe-2 measures depth and the camera, UperNet labels walls / floor / ceiling / windows / doors, and StageAI fits the room box and projects the photo onto every surface, so walls keep their windows, doors and paint and the floor keeps its boards. About 10 s per photo on an M1 Pro. | macOS (Apple GPU), Linux/Windows (CPU or NVIDIA) |
| **Guided photo layout** | You mark 4 floor corners on a photo. StageAI projects the floor onto a texture and builds a real rectangular room (floor, 4 walls, optional ceiling) at your dimensions. No AI. | Windows, macOS, Linux |
| **Import 3D scene** | Load a [WorldBuilder](https://github.com/AdamRolander/WorldBuilder) `scene_lite.glb` (or any self-contained GLB). Every mesh becomes an independent, editable object with its textures. | Windows, macOS, Linux |
| **WorldBuilder AI** | Runs the real upstream pipeline (Qwen3-VL → SAM 3 → SAM 3D Objects → WorldBuilder room fitting/placement/export) in a separate environment, then imports the result. | **Linux x86-64 + NVIDIA GPU with ~24 GB VRAM only** |

Plus an **AI furniture designer**: describe any piece in a chat ("round oak dining table for 4", "white dresser with 6 drawers"), see it in 3D, ask for changes ("make it darker"), then add it to the room or save it to *My designs*. It uses [Groq](https://console.groq.com) (free key, default `openai/gpt-oss-120b`) when `GROQ_API_KEY` is set in `.env`, otherwise a free local model through [Ollama](https://ollama.com) (default `qwen3:8b`). When a **ready-made 3D model** matches ("grey sofa", "round dining table", "potted plant"), the AI picks it from the catalogue and StageAI resizes it (within ±25–35 % to keep its proportions) and recolours it if you asked for a colour. Only when nothing matches (e.g. a fridge) is the piece built from simple shapes, which looks stylised.

**Ready-made models:** 64 real furniture models from [Poly Haven](https://polyhaven.com) (CC0, free for any use): sofas, armchairs, dining and coffee tables, desks, beds, dressers, bookcases, lamps, plants, mirrors, clocks and a few appliances. Setup downloads them (about 100 MB) into `stageai/static/models/`; run `.venv/bin/python scripts/fetch_models.py` to download or finish them later. They appear in the furniture list with a *Real 3D* badge.

StageAI never presents the guided layout or an imported example as a new AI reconstruction. When full AI isn't possible on a machine, the app lists each unmet requirement and how to fix it.

## Quick start

**Windows (PowerShell, in the project folder)**

```powershell
.\setup.ps1          # local Python + deps + pinned WorldBuilder source + Three.js
.\launch.ps1         # opens http://127.0.0.1:5174 when ready; Ctrl+C stops
.\launch.ps1 -NoBrowser -Port 5175
```

You can also double-click `launch.cmd`. Add `-Dev` to setup for test tools and the demo fixture. Details are in [docs/WINDOWS.md](docs/WINDOWS.md).

**macOS / Linux**

```bash
./setup.sh           # or ./setup.sh --dev
./launch.sh          # ./launch.sh --no-browser --port 5175
```

**AI room from a photo (optional):** `./setup.sh --ai` installs PyTorch, transformers and MoGe. The two models (~1.8 GB, MIT licence) download from Hugging Face the first time you build a room.

**AI designer (optional):** either put a free Groq key in `.env` (`GROQ_API_KEY=...`), or install Ollama and run `ollama pull qwen3:8b`. Everything else works without it, and the designer tells you what's missing.

Setup needs Git. It uses `uv` (installed into `tools/uv` if missing) and a workspace-local Python 3.13 in `.venv`. It does not change PATH or the execution policy.

## Using the editor

The right panel shows **Your progress** (create → add furniture → arrange → save → download), and a hint at the top of the 3D view always says what to do next.

1. **Start a room.** Click *New room*, then choose *From a photo*, *Empty room* or *Open a 3D scene*.
2. **Photo rooms:** crop or rotate the photo. With **AI room** (the default when installed) just press *Build 3D room*; enter the ceiling height if you measured it. The room opens in **Photo view**, standing where the photo was taken (also in the *View* menu). With **Guided layout**, on step 2 drag the numbered dots to the floor corners: 1 back-left, 2 back-right, 3 front-right, 4 front-left. Enter the room size and tick *I measured these* if you measured it.
3. **Add furniture:** use *Design with AI*, pick a *Real 3D* model, or pick from the 14 simple shapes (sofa, lounge chair, coffee table, double bed, desk, wardrobe, sideboard, bookshelf, floor lamp, rug, plant, vase, door marker, window marker).
4. **Edit:** click an object. Drag the coloured arrows, or use the bar at the bottom (Move, Rotate, Resize, 90°, Copy, Delete). Name, colour, size and rotation are on the right, with the exact position under *Exact position*.
5. **View:** 3D orbit, Top plan, Walk (W S forward/back, A D sideways, drag or ← → / Q E to turn, Esc to exit), wireframe, floor/wall/ceiling switches, automatic wall cut-away.
   Floor/wall/ceiling switches, snapping and wireframe are in the *View* menu.
6. **Save** (Ctrl+S). **My rooms** lists your rooms, and *Back up* downloads a portable `.stageai` file.
7. **Download 3D** gives a GLB for Blender, Unity, Unreal or the web. The server checks the file before it downloads.

**Shortcuts:** + / − zoom (or the zoom buttons on the right of the 3D view), G / R / S, Delete, Ctrl+D duplicate, Ctrl+Z undo, Ctrl+Y or Ctrl+Shift+Z redo, Ctrl+S save, Home reset camera, Esc deselect or exit walk.

**Blender:** File → Import → glTF 2.0 (.glb/.gltf) → choose the export. Objects keep their names, metre scale and embedded textures.

## Honest limits

- AI room expects an **empty, rectangular room** (walls at right angles). Walls the photo doesn't show (usually the one behind the camera) are placed by estimate and painted the median wall colour; unseen floor is filled by mirroring the seen boards. Windows and doors are part of the wall picture, not 3D openings. Sizes come from MoGe's metric depth (typically within ~10 %); a measured ceiling height makes them exact in proportion.
- Guided layout is a **user-guided rectangular approximation**. It has no detection, segmentation or depth estimation. Photographed furniture stays flat in the floor texture, and hidden surfaces and exact sizes cannot be recovered.
- Dimensions are *estimated* unless you mark them *measured*.
- Door and window markers are placed objects. **They do not cut holes in walls.**
- Imported GLBs are flattened into independent meshes. Animation, original parenting, Draco and KTX2 are not supported. Multi-primitive meshes can become several objects.
- Ready-made models come from a fixed catalogue: the AI can choose and recolour them but not change their shape. Recolouring keeps the texture detail but changes the main material only (e.g. a sofa's fabric). Poly Haven has no modern fridge, oven or washing machine.
- Not included: non-rectangular rooms, wall handles or snapping, furniture collision, collision in imported rooms, automatic replacement of failed AI objects, texture editing, OBJ/FBX export.
- **Full WorldBuilder inference has not been run successfully in this build.** The development machine was an Apple M1 Pro, which upstream cannot support. See [docs/GPU.md](docs/GPU.md) and [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md).

## Project layout

```text
stageai/
  models.py      Pydantic schemas (scene v1, requests, jobs)
  storage.py     data/<32-hex-id>/ projects, atomic saves, .stageai bundles
  imaging.py     upload checks, EXIF→rotate→crop, floor homography
  glb.py         GLB validation, import normalization, export verification
  pipeline.py    capabilities/preflight, guided job, WorldBuilder subprocess, job queue
  designer.py    AI furniture designer (Groq or Ollama), spec checks, My designs library
  server.py      FastAPI routes + local-only origin guard + static editor
  static/        buildless editor: index.html, style.css, app.js, viewer.js,
                 furniture.js, designs.js, designer-ui.js, upload.js, api.js,
                 vendor/ (Three.js r160)
scripts/         serve.py, wb_worker.py, fetch_assets.py, fetch_test_scene.py,
                 browser_smoke.py, gizmo_smoke.py
tests/           test_api.py, test_designer.py (+ fixtures/, downloaded by fetch_test_scene.py)
docs/            WINDOWS, GPU, INSPECTION, PROJECT_FORMAT, TEST_RESULTS, TROUBLESHOOTING
upstream/WorldBuilder/   pinned upstream checkout (created by setup, git-ignored)
data/            your projects (git-ignored)
```

## API

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Liveness and version |
| GET | `/api/capabilities` | Hardware and AI prerequisites |
| GET / POST | `/api/projects` | List projects / create a blank one |
| POST | `/api/projects/upload` | Upload a photo (multipart). The original is kept byte-for-byte |
| POST | `/api/projects/{id}/reconstruct` | Queue a guided or WorldBuilder job |
| GET | `/api/projects/{id}/job` | Durable job progress and errors |
| GET / PUT / DELETE | `/api/projects/{id}` | Load / save / delete a project |
| GET | `/api/projects/{id}/assets/{file}` | A validated project-local asset |
| POST | `/api/import/glb?scale=1&name=` | Import a GLB (raw body) |
| POST | `/api/projects/{id}/export` | Validate a browser-made GLB and return it |
| GET | `/api/projects/{id}/bundle` | Download a portable `.stageai` |
| POST | `/api/import/project` | Open a `.stageai` (raw body) |
| GET | `/api/designer/status` | Is the local AI model ready? |
| POST | `/api/designer/chat` | One designer chat turn → parametric furniture spec |
| GET / POST / DELETE | `/api/library[/{id}]` | My designs |

Interactive API docs are at `/api/docs`. Cross-origin browser requests that change data are rejected.

## Tests

```bash
.venv/bin/python -m pytest                     # API + pipeline (Windows: .venv\Scripts\python -m pytest)
.venv/bin/python scripts/browser_smoke.py --url http://127.0.0.1:5174/
.venv/bin/python scripts/gizmo_smoke.py   --url http://127.0.0.1:5174/
.venv/bin/python scripts/photo3d_smoke.py --url http://127.0.0.1:5174/ --photo path/to/empty-room.jpg   # needs --ai setup
```

The browser tests use your installed Chrome or Edge. For a clean QA run, start the server with `STAGEAI_DATA_DIR` pointing at a temporary folder. Results from the latest run are in [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md).

## Licenses

StageAI is MIT licensed ([LICENSE](LICENSE)). WorldBuilder (MIT), its Blender extension (GPL-3.0) and Three.js (MIT) keep their own licenses. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Model weights are not redistributed.
