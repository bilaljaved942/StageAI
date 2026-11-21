"""StageAI web API (FastAPI). The Next.js app in web/ talks to this.

Flow:
  1. POST /api/rooms            upload a photo -> analysis (Steps 1-5) -> room-type suggestion
  2. POST /api/rooms/{id}/stage pick room type + style + speed -> a job in the queue
  3. GET  /api/jobs/{id}        poll status until "done"
  4. GET  /api/files/{id}/...   the before / after / download images

Run:  .venv/bin/uvicorn stageai.api.server:app --port 8000
Needs ComfyUI running (scripts/start_comfy.sh) for staging.
"""

import functools
import json
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from stageai.analysis import depth, room_type, segmentation
from stageai.analysis.pipeline import RoomAnalysis, analyze
from stageai.config import AMBIGUOUS_ROOM_TYPES, ROOM_TYPES
from stageai.generation.prompts import available_styles, load_style
from stageai.stager import stage_room

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "outputs" / "web"
DATA.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
ENGINES = {
    "preview": {"label": "Fast", "detail": "About 1 minute", "seconds_per_attempt": 55},
    "sdxl": {"label": "Best quality", "detail": "About 4 minutes", "seconds_per_attempt": 215},
}
MAX_ATTEMPTS = 3

# ---- One GPU, shared: the vision models must not run at the same time from two threads ----
_gpu = threading.RLock()


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(*a, **k):
        with _gpu:
            return fn(*a, **k)
    return wrapper


segmentation.segment = _locked(segmentation.segment)
depth.estimate_depth = _locked(depth.estimate_depth)
room_type.suggest_room_type = _locked(room_type.suggest_room_type)


# ---- In-memory state (fine for a single-machine demo) ----
@dataclass
class Room:
    id: str
    analysis: RoomAnalysis
    suggestion: str
    confident: bool


@dataclass
class Job:
    id: str
    room_id: str
    room_type: str
    style: str
    engine: str
    status: str = "queued"          # queued | running | done | failed
    attempt: int = 0
    attempts: list[dict] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    error: str | None = None
    result: dict | None = None


rooms: dict[str, Room] = {}
jobs: dict[str, Job] = {}
job_queue: "queue.Queue[str]" = queue.Queue()
_engines: dict[str, object] = {}


def _engine(name: str):
    if name not in _engines:
        from stageai.generation.comfy_engine import ComfySDXLEngine
        _engines[name] = ComfySDXLEngine(preview=(name == "preview"))
    return _engines[name]


def _comfy_up() -> bool:
    from stageai.generation.comfy_client import ComfyClient
    import os
    return ComfyClient(os.environ.get("STAGEAI_COMFY_URL", "http://127.0.0.1:8188")).is_up()


def _run_job(job: Job) -> None:
    room = rooms[job.room_id]
    out = DATA / job.room_id / job.id
    out.mkdir(parents=True, exist_ok=True)

    def on_attempt(n, att):
        q = att.qc
        job.attempts.append({"n": n, "seed": att.seed, "seconds": round(att.result.seconds, 1),
                             "passed": q.passed, "reasons": q.reasons,
                             "furniture": sorted(q.furniture_found)})
        att.final.save(out / f"attempt{n}.jpg", quality=92)
        if not q.passed and n < MAX_ATTEMPTS:
            job.attempt = n + 1

    job.attempt = 1
    res = stage_room(room.analysis, _engine(job.engine), load_style(job.style), job.room_type,
                     max_attempts=MAX_ATTEMPTS, on_attempt=on_attempt)
    best = res.best
    best.final.save(out / "staged.png")
    best.final.save(out / "staged.jpg", quality=92)
    job.result = {
        "image": f"/api/files/{job.room_id}/{job.id}/staged.jpg",
        "download": f"/api/files/{job.room_id}/{job.id}/staged.png",
        "before": f"/api/files/{job.room_id}/input.jpg",
        "passed": res.passed,
        "best_attempt": res.attempts.index(best) + 1,
        "seconds": round(res.total_seconds, 1),
        "cost_usd": round(res.total_cost, 4),
        "furniture": sorted(best.qc.furniture_found),
        "width": best.final.width, "height": best.final.height,
    }
    (out / "summary.json").write_text(json.dumps({
        "room_type": job.room_type, "style": job.style, "engine": job.engine, **job.result,
        "attempts": job.attempts, "prompt": best.result.prompt}, indent=2))


def _worker() -> None:
    while True:
        job = jobs[job_queue.get()]
        job.status, job.started = "running", time.time()
        try:
            _run_job(job)
            job.status = "done"
        except Exception as e:  # report to the user, keep the worker alive
            job.status, job.error = "failed", str(e)
        finally:
            job.finished = time.time()
            job_queue.task_done()


threading.Thread(target=_worker, daemon=True, name="stageai-worker").start()

# ---- API ----
app = FastAPI(title="StageAI")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health")
def health():
    return {"ok": True, "comfy": _comfy_up(), "queued": job_queue.qsize()}


@app.get("/api/options")
def options():
    styles = []
    for key in available_styles():
        s = load_style(key)
        styles.append({"key": s.key, "name": s.name, "description": s.description, "palette": list(s.palette)})
    return {"styles": styles, "room_types": ROOM_TYPES,
            "engines": [{"key": k, **v} for k, v in ENGINES.items()], "max_attempts": MAX_ATTEMPTS}


@app.post("/api/rooms")
def upload_room(file: UploadFile = File(...)):
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "Please upload a JPG, PNG or WebP photo.")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "That photo is too large (max 20 MB).")

    room_id = uuid.uuid4().hex[:12]
    folder = DATA / room_id
    folder.mkdir(parents=True)
    src = folder / f"upload{ALLOWED_TYPES[file.content_type]}"
    src.write_bytes(data)
    try:
        a = analyze(src)
    except Exception as e:
        raise HTTPException(422, f"Could not read that image: {e}")
    a.image.save(folder / "input.jpg", quality=92)

    if a.paint_mask.mean() < 0.03:
        raise HTTPException(422, "We couldn't find enough visible floor in this photo. "
                                 "Try a wider shot that shows the floor.")

    sugg = a.room["suggestion"]
    rooms[room_id] = Room(room_id, a, sugg, not a.room["needs_user_confirmation"])
    return {"room_id": room_id, "image": f"/api/files/{room_id}/input.jpg",
            "width": a.image.width, "height": a.image.height,
            "suggestion": sugg, "confident": not a.room["needs_user_confirmation"],
            "ambiguous": sugg in AMBIGUOUS_ROOM_TYPES,
            "floor_share": round(float(a.groups["floor"].mean()), 3)}


class StageRequest(BaseModel):
    room_type: str
    style: str
    engine: str = "preview"


@app.post("/api/rooms/{room_id}/stage")
def stage(room_id: str, req: StageRequest):
    if room_id not in rooms:
        raise HTTPException(404, "Room not found. Please upload the photo again.")
    if req.room_type not in ROOM_TYPES:
        raise HTTPException(400, f"Unknown room type '{req.room_type}'.")
    if req.style not in available_styles():
        raise HTTPException(400, f"Unknown style '{req.style}'.")
    if req.engine not in ENGINES:
        raise HTTPException(400, f"Unknown speed '{req.engine}'.")
    if not _comfy_up():
        raise HTTPException(503, "The image generator (ComfyUI) is not running. Start it with scripts/start_comfy.sh.")
    job = Job(uuid.uuid4().hex[:12], room_id, req.room_type, req.style, req.engine)
    jobs[job.id] = job
    job_queue.put(job.id)
    return {"job_id": job.id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    ahead = sum(1 for j in jobs.values() if j.status == "queued" and j.created < job.created)
    per = ENGINES[job.engine]["seconds_per_attempt"]
    elapsed = time.time() - job.started if job.started else 0
    return {"id": job.id, "status": job.status, "attempt": min(job.attempt, MAX_ATTEMPTS),
            "max_attempts": MAX_ATTEMPTS, "attempts": job.attempts, "queue_position": ahead,
            "elapsed": round(elapsed, 1), "estimate": per, "error": job.error, "result": job.result,
            "room_type": job.room_type, "style": job.style, "engine": job.engine}


@app.get("/api/files/{room_id}/{name}")
@app.get("/api/files/{room_id}/{job_id}/{name}")
def files(room_id: str, name: str, job_id: str | None = None):
    base = DATA.resolve()
    path = (DATA / room_id / job_id / name if job_id else DATA / room_id / name).resolve()
    if not path.is_relative_to(base) or not path.is_file() or path.suffix not in {".jpg", ".png"}:
        raise HTTPException(404, "File not found.")
    headers = {}
    if path.suffix == ".png":
        job = jobs.get(job_id or "")
        label = f"{job.style}-{job.room_type.replace(' ', '-')}" if job else "room"
        headers["Content-Disposition"] = f'attachment; filename="stageai-{label}.png"'
    return FileResponse(path, headers=headers)
