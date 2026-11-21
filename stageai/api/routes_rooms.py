"""Rooms (uploaded photos), staging jobs and the files that belong to them.

Every query is filtered by the logged-in user, so users only ever see their own data.
"""

import io
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stageai.api.db import get_db
from stageai.api.models import Job, Room, User, now
from stageai.api.security import current_user
from stageai.api.settings import get_settings
from stageai.api.storage import get_storage, room_prefix
from stageai.config import AMBIGUOUS_ROOM_TYPES, ROOM_TYPES
from stageai.generation.prompts import available_styles

router = APIRouter(prefix="/api", tags=["rooms"])

ALLOWED_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
ENGINES = {"preview": 55, "sdxl": 215}  # typical seconds per attempt on an M1 Pro


def file_url(key: str | None) -> str | None:
    return f"/api/files/{key}" if key else None


def job_out(j: Job, db: Session | None = None) -> dict:
    ahead = 0
    if db is not None and j.status == "queued":
        ahead = db.scalar(select(func.count()).select_from(Job)
                          .where(Job.status.in_(["queued", "running"]), Job.created_at < j.created_at)) or 0
    elapsed = 0.0
    if j.started_at:
        end = j.finished_at or now()
        elapsed = (end - j.started_at).total_seconds()
    return {
        "id": j.id, "room_id": j.room_id, "status": j.status,
        "room_type": j.room_type, "style": j.style, "engine": j.engine,
        "attempt": j.attempt, "max_attempts": get_settings().max_attempts, "attempts": j.attempts or [],
        "queue_position": ahead, "elapsed": round(elapsed, 1), "estimate": ENGINES.get(j.engine, 60),
        "error": j.error,
        "result": None if j.status != "done" else {
            "image": file_url(j.preview_key), "download": file_url(j.result_key) + "?download=1",
            "passed": j.passed, "seconds": j.seconds, "cost_usd": j.cost_usd, "furniture": j.furniture or [],
        },
        "created_at": j.created_at.isoformat(),
    }


def room_out(r: Room, with_jobs: bool = False) -> dict:
    done = [j for j in r.jobs if j.status == "done"]
    out = {
        "id": r.id, "title": r.title, "status": r.status, "error": r.error,
        "image": file_url(r.input_key or r.original_key),
        "width": r.width, "height": r.height,
        "suggestion": r.suggestion, "confident": r.confident,
        "ambiguous": r.suggestion in AMBIGUOUS_ROOM_TYPES,
        "versions": len(done),
        "cover": file_url(done[-1].preview_key) if done else file_url(r.input_key or r.original_key),
        "created_at": r.created_at.isoformat(),
    }
    if with_jobs:
        out["jobs"] = [job_out(j) for j in r.jobs]
    return out


def _own_room(db: Session, user: User, room_id: str) -> Room:
    room = db.get(Room, room_id)
    if not room or room.user_id != user.id:
        raise HTTPException(404, "Room not found.")
    return room


@router.post("/rooms", status_code=201)
def upload_room(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "Please upload a JPG, PNG or WebP photo.")
    data = file.file.read(s.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"That photo is too large (max {s.max_upload_mb} MB).")
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(415, "That file doesn't look like a valid image.")

    room = Room(user_id=user.id, title=Path(file.filename or "Room photo").stem[:200], original_key="")
    db.add(room)
    db.flush()
    room.original_key = get_storage().save(
        f"{room_prefix(user.id, room.id)}/original{ALLOWED_TYPES[file.content_type]}", data)
    db.commit()
    return room_out(room)


@router.get("/rooms")
def list_rooms(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rooms = db.scalars(select(Room).where(Room.user_id == user.id).order_by(Room.created_at.desc())).all()
    return [room_out(r) for r in rooms]


@router.get("/rooms/{room_id}")
def get_room(room_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return room_out(_own_room(db, user, room_id), with_jobs=True)


@router.delete("/rooms/{room_id}")
def delete_room(room_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room = _own_room(db, user, room_id)
    if any(j.status in ("queued", "running") for j in room.jobs):
        raise HTTPException(409, "This room is still being staged. Try again when it finishes.")
    db.delete(room)
    db.commit()
    get_storage().delete_prefix(room_prefix(user.id, room_id))
    return {"ok": True}


class StageIn(BaseModel):
    room_type: str
    style: str
    engine: str = "preview"


@router.post("/rooms/{room_id}/stage", status_code=201)
def stage(room_id: str, body: StageIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room = _own_room(db, user, room_id)
    if room.status != "ready":
        raise HTTPException(409, "This photo isn't ready yet." if room.status != "failed" else room.error)
    if body.room_type not in ROOM_TYPES:
        raise HTTPException(400, f"Unknown room type '{body.room_type}'.")
    if body.style not in available_styles():
        raise HTTPException(400, f"Unknown style '{body.style}'.")
    if body.engine not in ENGINES:
        raise HTTPException(400, f"Unknown speed '{body.engine}'.")
    if any(j.status in ("queued", "running") for j in room.jobs):
        raise HTTPException(409, "This room is already being staged.")
    job = Job(room_id=room.id, user_id=user.id, room_type=body.room_type, style=body.style, engine=body.engine)
    db.add(job)
    db.commit()
    return job_out(job, db)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job or job.user_id != user.id:
        raise HTTPException(404, "Job not found.")
    return job_out(job, db)


@router.get("/files/{key:path}")
def get_file(key: str, download: bool = Query(False), user: User = Depends(current_user)):
    # Keys start with users/<owner id>/..., so ownership is part of the key.
    if not key.startswith(f"users/{user.id}/"):
        raise HTTPException(404, "File not found.")
    storage = get_storage()
    if not storage.exists(key):
        raise HTTPException(404, "File not found.")
    headers = {"Cache-Control": "private, max-age=86400"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{Path(key).name}"'
    return FileResponse(storage.path(key), headers=headers)
