"""GPU worker: takes work from the database and runs the AI pipeline.

    python -m stageai.worker

Loop:
  1. new rooms   -> analysis (Steps 1-5): room-type suggestion, floor check, resized input
  2. queued jobs -> staging (Steps 6-7): generate, lock, check, retry; save the result

The API never runs models itself, so this process can later move to a cloud GPU
while the API stays on a small server.
"""

import io
import logging
import signal
import threading
import time
from collections import OrderedDict

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from stageai.api.db import SessionLocal
from stageai.api.models import Job, Room, WorkerHeartbeat, now
from stageai.api.settings import get_settings
from stageai.api.storage import get_storage, room_prefix

log = logging.getLogger("stageai.worker")
MIN_PAINT_SHARE = 0.03          # less paintable floor than this: ask for a wider photo
CACHE_SIZE = 8                  # analysed rooms kept in memory (re-analysed on a miss, ~5 s)

_cache: "OrderedDict[str, object]" = OrderedDict()
_engines: dict[str, object] = {}
_stop = False
_busy = False
HEARTBEAT_EVERY_S = 5


def _remember(room_id: str, analysis) -> None:
    _cache[room_id] = analysis
    _cache.move_to_end(room_id)
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)


def _analysis_for(room: Room):
    from stageai.analysis.pipeline import analyze
    if room.id in _cache:
        _cache.move_to_end(room.id)
        return _cache[room.id]
    a = analyze(get_storage().path(room.original_key))
    _remember(room.id, a)
    return a


def _engine(name: str):
    if name not in _engines:
        from stageai.generation.comfy_engine import ComfySDXLEngine
        _engines[name] = ComfySDXLEngine(url=get_settings().comfy_url, preview=(name == "preview"))
    return _engines[name]


def _jpeg(img, quality=90) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _claim(db: Session, model, from_status: str, to_status: str):
    """Take the oldest item in `from_status`, mark it `to_status`. Safe with several workers (Postgres)."""
    q = select(model).where(model.status == from_status).order_by(model.created_at).limit(1)
    if db.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    item = db.scalars(q).first()
    if item:
        item.status = to_status
        if hasattr(item, "started_at"):
            item.started_at = now()
        db.commit()
    return item


def analyze_room(db: Session, room: Room) -> None:
    try:
        a = _analysis_for(room)
        if float(a.paint_mask.mean()) < MIN_PAINT_SHARE:
            room.status, room.error = "failed", ("We couldn't find enough visible floor in this photo. "
                                                 "Try a wider shot that shows the floor.")
        else:
            room.input_key = get_storage().save(f"{room_prefix(room.user_id, room.id)}/input.jpg", _jpeg(a.image, 92))
            room.width, room.height = a.image.size
            room.suggestion = a.room["suggestion"]
            room.confident = not a.room["needs_user_confirmation"]
            room.floor_share = round(float(a.groups["floor"].mean()), 3)
            room.status = "ready"
    except Exception as e:  # unreadable image etc.
        log.exception("analysis failed for room %s", room.id)
        room.status, room.error = "failed", f"We couldn't read this photo ({e.__class__.__name__})."
    db.commit()


def stage_job(db: Session, job: Job) -> None:
    from stageai.generation.prompts import load_style
    from stageai.stager import stage_room

    room = db.get(Room, job.room_id)
    prefix = f"{room_prefix(room.user_id, room.id)}/jobs/{job.id}"
    max_attempts = get_settings().max_attempts
    job.attempt = 1
    db.commit()

    def on_attempt(n, att):
        q = att.qc
        job.attempts = [*job.attempts, {"n": n, "seed": att.seed, "seconds": round(att.result.seconds, 1),
                                        "passed": q.passed, "reasons": q.reasons,
                                        "furniture": sorted(q.furniture_found)}]
        if not q.passed and n < max_attempts:
            job.attempt = n + 1
        db.commit()

    try:
        res = stage_room(_analysis_for(room), _engine(job.engine), load_style(job.style), job.room_type,
                         max_attempts=max_attempts, on_attempt=on_attempt)
        best = res.best
        name = f"stageai-{job.style}-{job.room_type.replace(' ', '-')}"
        storage = get_storage()
        job.result_key = storage.save(f"{prefix}/{name}.png", _png(best.final))
        job.preview_key = storage.save(f"{prefix}/{name}.jpg", _jpeg(best.final, 90))
        job.passed = res.passed
        job.seconds = round(res.total_seconds, 1)
        job.cost_usd = round(res.total_cost, 4)
        job.furniture = sorted(best.qc.furniture_found)
        job.prompt = best.result.prompt
        job.status = "done"
    except Exception as e:
        log.exception("staging failed for job %s", job.id)
        job.status = "failed"
        job.error = ("The image generator isn't running. Please try again in a minute."
                     if "ComfyUI is not running" in str(e) else f"Staging failed: {e}")
    job.finished_at = now()
    db.commit()


def heartbeat_loop() -> None:
    """Runs in a thread, so the site sees the worker as alive even during a 10-minute job."""
    while not _stop:
        try:
            with SessionLocal() as db:
                hb = db.get(WorkerHeartbeat, 1)
                if hb is None:
                    db.add(WorkerHeartbeat(id=1, last_seen=now(), busy=_busy))
                else:
                    hb.last_seen, hb.busy = now(), _busy
                db.commit()
        except Exception:
            log.exception("heartbeat failed")
        time.sleep(HEARTBEAT_EVERY_S)


def recover(db: Session) -> None:
    """Anything left half-done by a crash goes back in the queue."""
    db.execute(update(Room).where(Room.status == "analyzing").values(status="queued"))
    db.execute(update(Job).where(Job.status == "running")
               .values(status="queued", attempt=0, attempts=[], started_at=None))
    db.commit()


def run_once(db: Session) -> bool:
    """Do one piece of work. Rooms first: analysis is quick and the user is waiting on it."""
    global _busy
    room = _claim(db, Room, "queued", "analyzing")
    if room:
        _busy = True
        analyze_room(db, room)
        _busy = False
        return True
    job = _claim(db, Job, "queued", "running")
    if job:
        _busy = True
        stage_job(db, job)
        _busy = False
        return True
    return False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    def stop(*_):
        global _stop
        _stop = True
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    with SessionLocal() as db:
        recover(db)
    threading.Thread(target=heartbeat_loop, daemon=True, name="heartbeat").start()
    log.info("worker started")
    while not _stop:
        with SessionLocal() as db:
            worked = run_once(db)
        if not worked:
            time.sleep(1.0)
    log.info("worker stopped")


if __name__ == "__main__":
    main()
