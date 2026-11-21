"""StageAI web API (FastAPI).

This process is light: no PyTorch. It handles accounts, uploads, history and
files, and puts work in the database. The GPU work (analysis + staging) is done
by the separate worker process:  python -m stageai.worker

Run:  .venv/bin/uvicorn stageai.api.main:app --port 8000
"""

from datetime import timedelta

import requests
from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from stageai.api.db import get_db
from stageai.api.models import WorkerHeartbeat, now
from stageai.api.routes_auth import router as auth_router
from stageai.api.routes_rooms import ENGINES, router as rooms_router
from stageai.api.settings import get_settings
from stageai.config import ROOM_TYPES
from stageai.generation.prompts import available_styles, load_style

app = FastAPI(title="StageAI API")
app.include_router(auth_router)
app.include_router(rooms_router)

ENGINE_INFO = {
    "preview": {"label": "Fast", "detail": "About 1 minute"},
    "sdxl": {"label": "Best quality", "detail": "About 4 minutes"},
}


def _comfy_up() -> bool:
    try:
        return requests.get(get_settings().comfy_url, timeout=2).ok
    except requests.RequestException:
        return False


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    hb = db.get(WorkerHeartbeat, 1)
    worker_up = bool(hb and now() - hb.last_seen < timedelta(seconds=30))
    return {"ok": True, "comfy": _comfy_up(), "worker": worker_up}


@app.get("/api/options")
def options():
    styles = []
    for key in available_styles():
        s = load_style(key)
        styles.append({"key": s.key, "name": s.name, "description": s.description, "palette": list(s.palette)})
    return {"styles": styles, "room_types": ROOM_TYPES,
            "engines": [{"key": k, "seconds_per_attempt": v, **ENGINE_INFO[k]} for k, v in ENGINES.items()],
            "max_attempts": get_settings().max_attempts}
