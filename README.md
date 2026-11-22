# StageAI: AI Virtual Staging for Real Estate Photos

Upload a photo of an **empty room**, pick a style, and get the **same room furnished**.
Walls, windows, doors and floors stay exactly as they were, because they are put back pixel for pixel after generation.

Everything runs on **free, open models** on your own machine (Apple Silicon or an NVIDIA GPU). There are no paid APIs.

## ▶️ Demo video

**[Watch the 1.5-minute demo on Loom](https://www.loom.com/share/18cbb1892ba5430484c33fd38ffa6cb8)**: upload an empty room, choose a room type and style,
get the furnished room, compare before/after and download.

## Features

- **Full-stack web app** (Next.js + FastAPI + PostgreSQL): sign up / log in, upload, pick room type / style / speed,
  live progress, before/after slider, download
- **Your rooms, saved**: every upload and every staged version is stored per user, with a "My rooms" history page
- **Background AI worker**: GPU work runs in a separate process that takes jobs from the database, so jobs survive restarts
- **Room understanding**: segmentation, depth, perspective lines and room-type suggestion
- **Furniture generation**: SDXL inpainting guided by ControlNet (depth + lines), so furniture matches the room's perspective
- **Structure lock**: only new furniture is kept, and the rest of the photo is restored from the original
- **Automatic quality checks**: SSIM, edge recall, depth match and key-furniture detection. On failure it **retries with a new seed**.
- **Two speeds**: *Fast* (SDXL-Lightning, ~1 min) and *Best quality* (SDXL 30 steps, ~4 min) on an M1 Pro
- **Style packs** in YAML (Modern, Scandinavian, Luxury); add a new style without code changes
- **CLI** for batch use and debugging, with a QC sheet for each attempt

## How it works

```
 photo ──► 1. Analyse ──────────► 2. Generate ───────────► 3. Lock ───────────► 4. Check ──► result
           SegFormer (what is      SDXL inpainting in       keep furniture only,   SSIM / edges / depth /
           where), Depth Anything, ComfyUI + ControlNet     original pixels        key furniture found?
           OpenCV lines, CLIP      (depth + lines)          everywhere else        fail → retry new seed
           → paint / protect masks
```

| Step | Model / tool | Job |
|---|---|---|
| Segmentation | `nvidia/segformer-b5-finetuned-ade-640-640` | Label wall, floor, window, door, ceiling, fixtures |
| Depth | `depth-anything/Depth-Anything-V2-Small-hf` | 3D shape of the room |
| Lines | OpenCV LSD + Canny | Wall corners, window and door frames |
| Room type | `openai/clip-vit-large-patch14` + fixture rules | Suggests the room type (the user confirms) |
| Generation | `RealVisXL V5` (SDXL) + `xinsir ControlNet Union ProMax` | Draws furniture inside the paint mask only |
| Fast mode | `ByteDance SDXL-Lightning` 8-step LoRA | ~4× faster generation |
| Lock + QC | SegFormer again, SSIM, depth | Keeps only furniture, checks the result |

**Masks.** *Paint* = floor + the lower band of wall (sofa backs, headboards, wall art).
*Protect* = windows, doors, ceiling, kitchen/bath fixtures, plus radiator-sized objects found from closed edge outlines.

**Structure lock.** The output is segmented again. Anything that is not room surface is treated as furniture, and
everything else gets the original pixels back. Shadows are carried over as a brightness change only (relative to the
model's own floor tone), so the real floor material is preserved.

**Quality checks** (on the raw output, in the locked area): SSIM ≥ 0.80, edge recall ≥ 0.75, aligned depth
difference ≤ 0.08, furniture share ≥ 8%, and the key item for the room type is present (sofa / bed / table / desk).
It makes up to 3 attempts. If none pass, the best one is returned and flagged for review.

## Tech stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4 |
| API | FastAPI, Pydantic, httpOnly-cookie JWT sessions, Argon2 password hashing |
| Database | PostgreSQL 17 (Docker), SQLAlchemy 2, Alembic migrations |
| Worker | Python process that takes jobs from the database (`SELECT … FOR UPDATE SKIP LOCKED`) |
| Vision | PyTorch (MPS / CUDA), Hugging Face Transformers, OpenCV |
| Generation | ComfyUI (API mode), SDXL, ControlNet, LoRA |
| Tests | pytest (vision logic + API: auth, privacy between users, worker), Playwright end-to-end |

## Project structure

```
stageai/
├── stageai/
│   ├── analysis/      # Steps 1-5: load, segmentation, depth, lines, room type, masks
│   ├── generation/    # engines: ComfyUI SDXL (+ fast preview), optional Gemini; prompts, pricing
│   ├── qc/            # structure lock + quality checks
│   ├── styles/        # style packs (YAML)
│   ├── api/           # FastAPI: main.py, auth + rooms routes, models (SQLAlchemy), storage, security
│   ├── worker.py      # GPU worker: analysis + staging jobs from the database
│   ├── stager.py      # generate → lock → check → retry loop
│   └── config.py      # model names, class groups, settings
├── web/               # Next.js frontend (home, login, sign up, new room, my rooms, room page)
├── migrations/        # Alembic database migrations
├── docker-compose.yml # PostgreSQL for local development
├── scripts/           # setup_comfy.sh, start_web.sh, start_comfy.sh, analyze.py, stage.py
├── tests/
└── requirements.txt
```

## Getting started

**Requirements**
- macOS on Apple Silicon (16 GB+ RAM, 32 GB recommended) or Linux with an NVIDIA GPU (12 GB+ VRAM)
- Python 3.11 and [uv](https://docs.astral.sh/uv/)
- Node.js 20+
- Docker (for PostgreSQL)
- About 15 GB of free disk space for models

```bash
# 1. Python environment
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.txt

# 2. ComfyUI + model weights (~9 GB download, one time)
./scripts/setup_comfy.sh

# 3. Frontend dependencies
cd web && npm install && cd ..

# 4. Start everything: PostgreSQL (:5433) + migrations, ComfyUI (:8188), API (:8000), AI worker, website (:3000)
./scripts/start_web.sh
```

Open **http://localhost:3000**, create an account and upload a photo. The vision models (SegFormer, Depth Anything,
CLIP) download from Hugging Face on the first upload.

Run the parts by hand instead:
```bash
docker compose up -d                                   # PostgreSQL
.venv/bin/alembic upgrade head                         # create / update tables
./scripts/start_comfy.sh                               # image generator
.venv/bin/uvicorn stageai.api.main:app --port 8000     # API (no PyTorch, light)
.venv/bin/python -m stageai.worker                     # AI worker (GPU)
cd web && npm run dev                                  # website
```

```
Browser ──► Next.js (:3000) ──/api/*──► FastAPI (:8000) ──► PostgreSQL (users, rooms, jobs)
                                             │                    ▲
                                             ▼                    │ takes queued work
                                       file storage ◄──── AI worker ──► ComfyUI (SDXL)
```

Optional settings are in [`.env.example`](.env.example). Defaults work for a local run.

## Command line

```bash
# room analysis only → outputs/analysis/<photo>/ (panel.jpg, masks, depth, lines, analysis.json)
.venv/bin/python scripts/analyze.py path/to/room.jpg

# full staging (ComfyUI must be running: ./scripts/start_comfy.sh)
.venv/bin/python scripts/stage.py room.jpg --style modern --engine preview --room "living room"   # ~1 min
.venv/bin/python scripts/stage.py room.jpg --style luxury --engine sdxl --room bedroom            # ~4 min
```

`stage.py` writes `outputs/staged/<photo>/<engine>_<style>/`:
- `final.png` and `before_after.jpg`
- `qc_sheet.jpg`: for each attempt, the raw output, what was kept, and the result
- `summary.json`: scores, seeds, time and cost
- `comfy_workflow_api.json`: the exact ComfyUI graph used

## API

All routes except `/api/health`, `/api/options` and the auth routes need a logged-in session (httpOnly cookie).
Every query is filtered by the user, so users only see their own rooms, jobs and files.

| Method | Path | What it does |
|---|---|---|
| `POST` | `/api/auth/signup` | `{email, password, name}`: create account + log in |
| `POST` | `/api/auth/login` / `/api/auth/logout` | Start / end the session |
| `GET` | `/api/auth/me` | The logged-in user |
| `GET` | `/api/health` | API, worker and ComfyUI status |
| `GET` | `/api/options` | Styles, room types, speeds |
| `POST` | `/api/rooms` | Upload a photo (multipart `file`). The worker analyses it (`queued → analyzing → ready`). |
| `GET` | `/api/rooms` | My rooms (history) |
| `GET` / `DELETE` | `/api/rooms/{id}` | A room with all its staged versions / delete it and its files |
| `POST` | `/api/rooms/{id}/stage` | `{room_type, style, engine}` → a queued job |
| `GET` | `/api/jobs/{id}` | Status (`queued` / `running` / `done` / `failed`), attempts, result |
| `GET` | `/api/files/{key}` | A stored image (owner only); `?download=1` to download |

## Engines

| Engine | Speed (M1 Pro) | Cost | Notes |
|---|---|---|---|
| `preview` (Fast) | ~1 min | free (local) | SDXL + Lightning 8-step LoRA |
| `sdxl` (Best quality) | ~3.5–4 min | free (local) | SDXL, 30 steps |
| `gemini` (CLI only) | ~10 s | ~$0.04/image | Optional; needs `GEMINI_API_KEY` |

On a cloud GPU (e.g. an RTX 4090) SDXL runs about 5–10× faster than on a Mac.

## Tests

```bash
.venv/bin/python -m pytest -q
```

## Known limits

- An empty bedroom and an empty living room look alike, so the room type is only a suggestion and the user confirms it.
- Very thin furniture parts (lamp poles) can be partly lost by the lock's clean-up.
- Close-up photos with little visible floor are rejected and the user is asked for a wider shot.
- One worker handles one job at a time (one GPU); more workers can run against the same database.

## Roadmap

- [x] User accounts (sign up / log in)
- [x] Database: save each user's uploads and staged results, plus a history page
- [ ] Sign in with Google, password reset
- [ ] Object storage for images (S3 compatible)
- [ ] Deploy with a cloud GPU worker
- [ ] Bulk mode (stage a whole listing), upscaling, cost dashboard

## Model licences

RealVisXL V5 and SDXL-Lightning: CreativeML OpenRAIL++-M. ControlNet Union (xinsir): Apache-2.0.
SegFormer: NVIDIA research licence (non-commercial). Depth Anything V2 Small: Apache-2.0. CLIP: MIT.
Check each licence before commercial use.
