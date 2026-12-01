"""FastAPI app: local single-user API + the buildless static editor."""
from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from . import __version__, designer, glb, imaging, pipeline, storage
from .models import ReconstructRequest, Scene

STATIC = Path(__file__).resolve().parent / "static"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"} | ({"testserver"} if os.environ.get("STAGEAI_TESTING") else set())
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

jobs = pipeline.JobManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    jobs.start()
    yield


app = FastAPI(title="StageAI", version=__version__, lifespan=lifespan, docs_url="/api/docs",
              redoc_url=None, openapi_url="/api/openapi.json")


def error(status: int, code: str, message: str, fix: str = "") -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "fix": fix}}, status_code=status)


@app.middleware("http")
async def local_only(request: Request, call_next):
    if (request.url.hostname or "") not in LOCAL_HOSTS:
        return error(403, "forbidden_host", "StageAI only answers on localhost.")
    if request.method not in SAFE_METHODS:
        # Same-origin only: the Origin must be exactly the local host the request was sent to.
        origin = request.headers.get("origin")
        if origin is not None:
            o = urlparse(origin)
            if origin == "null" or o.netloc != request.headers.get("host") or o.hostname not in LOCAL_HOSTS:
                return error(403, "cross_origin", "Cross-origin requests are not allowed.")
        if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return error(403, "cross_origin", "Cross-origin requests are not allowed.")
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    else:
        # App files: always ask the server (cheap 304 via ETag), so an update never mixes old and new scripts.
        resp.headers.setdefault("Cache-Control", "no-cache")
    return resp


@app.exception_handler(storage.StorageError)
async def _storage_err(_: Request, e: storage.StorageError):
    return error(e.status, e.code, e.message)


@app.exception_handler(imaging.ImageError)
async def _image_err(_: Request, e: imaging.ImageError):
    return error(e.status, e.code, e.message)


@app.exception_handler(glb.GLBError)
async def _glb_err(_: Request, e: glb.GLBError):
    return error(e.status, e.code, e.message)


@app.exception_handler(designer.DesignerError)
async def _designer_err(_: Request, e: designer.DesignerError):
    return error(e.status, e.code, e.message, e.fix)


@app.exception_handler(ValidationError)
async def _val_err(_: Request, e: ValidationError):
    first = e.errors()[0] if e.errors() else {}
    loc = ".".join(str(x) for x in first.get("loc", []))
    return error(422, "invalid_data", f"{loc}: {first.get('msg', 'invalid value')}".strip(": "))


async def read_limited(stream, limit: int, what: str) -> bytes:
    chunks, size = [], 0
    async for chunk in stream:
        size += len(chunk)
        if size > limit:
            raise storage.StorageError(f"The {what} is too large.", 413, "too_large")
        chunks.append(chunk)
    return b"".join(chunks)


async def read_upload(f: UploadFile, limit: int, what: str) -> bytes:
    data = bytearray()
    while chunk := await f.read(1 << 20):
        data.extend(chunk)
        if len(data) > limit:
            raise storage.StorageError(f"The {what} is too large.", 413, "too_large")
    return bytes(data)


def project_payload(pid: str) -> dict:
    scene = storage.load_scene(pid)
    meta = storage.project_meta(pid)
    original = storage.original_photo(pid)
    return {"id": pid, "scene": scene.model_dump(), "has_original": original is not None,
            "original": original, "prepared": meta.get("prepared"),
            "reconstruct_settings": meta.get("reconstruct_settings"), "updated": meta.get("updated"),
            "job": jobs.get(pid)}


# ------------------------------------------------------------------ routes

@app.get("/api/health")
def health():
    return {"ok": True, "app": "StageAI", "version": __version__}


@app.get("/api/capabilities")
async def get_capabilities(refresh: bool = False):
    return await run_in_threadpool(pipeline.capabilities, refresh)


@app.get("/api/projects")
def list_projects():
    return {"projects": storage.list_projects()}


@app.post("/api/projects")
async def create_project(request: Request):
    body = await request.json() if await request.body() else {}
    scene = Scene.model_validate(body.get("scene", {"name": body.get("name") or "Untitled room"}))
    if scene.referenced_assets():
        raise storage.StorageError("A new project cannot reference assets.", 400, "missing_asset")
    pid = storage.create_project(scene)
    return project_payload(pid)


@app.post("/api/projects/upload")
async def upload_photo(file: UploadFile = File(...), name: Optional[str] = Form(None)):
    data = await read_upload(file, imaging.MAX_UPLOAD_BYTES, "photo (limit 25 MB)")
    info = await run_in_threadpool(imaging.validate_upload, file.filename or "", data)
    title = (name or re.sub(r"\.[^.]+$", "", file.filename or "") or "New room").strip()[:120] or "New room"
    pid = storage.create_project(Scene(name=title))
    pipeline.write_input_meta(pid, file.filename or "", data, info)
    return {"id": pid, "original": f"original{info.ext}", "width": info.width, "height": info.height,
            "format": info.format}


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return project_payload(pid)


@app.put("/api/projects/{pid}")
async def put_project(pid: str, request: Request):
    storage.project_dir(pid)
    try:
        body = await request.json()
    except ValueError:
        return error(400, "invalid_json", "Request body is not valid JSON.")
    scene = Scene.model_validate(body.get("scene", body) if isinstance(body, dict) else body)
    await run_in_threadpool(storage.save_scene, pid, scene)
    return {"ok": True, "updated": storage.project_meta(pid).get("updated")}


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    cur = jobs.get(pid)
    if cur and cur.get("status") in ("queued", "running"):
        return error(409, "busy", "This project is still processing.")
    storage.delete_project(pid)
    return {"ok": True}


@app.post("/api/projects/{pid}/reconstruct")
async def reconstruct(pid: str, req: ReconstructRequest):
    storage.project_dir(pid)
    if not storage.original_photo(pid):
        return error(400, "missing_original", "This project has no original photo.",
                     "Use 'New from photo' to upload one.")
    if req.mode == "guided":
        try:
            imaging.validate_corners(req.corners)
        except imaging.ImageError as e:
            return error(400, e.code, e.message)
    elif req.mode == "photo3d":
        from . import photo3d
        ok, _why = photo3d.available()
        if not ok:
            return error(409, "photo3d_unavailable", "The AI room models aren't installed.",
                         "Run: .venv/bin/pip install -r requirements-photo3d.txt, then restart StageAI.")
    else:
        try:
            await run_in_threadpool(pipeline.preflight, False)
        except pipeline.JobError as e:
            return error(409, e.code, e.message, e.fix)
    try:
        job = jobs.submit(pid, req)
    except pipeline.JobBusy:
        return error(409, "busy", "This project is already processing.")
    except pipeline.QueueFull:
        return error(429, "queue_full", "The processing queue is full. Try again when a job finishes.")
    return job.model_dump()


@app.get("/api/projects/{pid}/job")
def get_job(pid: str):
    storage.project_dir(pid)
    return pipeline.job_snapshot(jobs.get(pid))


@app.get("/api/projects/{pid}/assets/{filename}")
def get_asset(pid: str, filename: str):
    p = storage.asset_path(pid, filename)
    if filename in ("project.json", "job.json"):
        raise storage.StorageError("Asset not found.", 404, "not_found")
    return FileResponse(p, headers={"Cache-Control": "private, max-age=31536000, immutable"
                                    if re.match(r"^(floor|prepared|imported)-", filename) else "no-cache"})


@app.post("/api/import/glb")
async def import_glb(request: Request, scale: float = Query(1.0), name: Optional[str] = Query(None)):
    data = await read_limited(request.stream(), glb.MAX_IMPORT_BYTES, "GLB (limit 150 MB)")
    title = (name or "Imported scene").strip()[:120] or "Imported scene"
    pid = await run_in_threadpool(pipeline.import_glb_project, data, scale, title)
    return project_payload(pid)


@app.post("/api/projects/{pid}/export")
async def export_glb(pid: str, request: Request):
    scene = storage.load_scene(pid)
    data = await read_limited(request.stream(), glb.MAX_EXPORT_BYTES, "export")
    report = await run_in_threadpool(glb.verify_export, data)
    storage.atomic_write_bytes(storage.project_dir(pid) / "export.glb", data)
    fname = re.sub(r"[^A-Za-z0-9_-]+", "_", scene.name).strip("_") or "room"
    return Response(data, media_type="model/gltf-binary", headers={
        "Content-Disposition": f'attachment; filename="{fname}.glb"',
        "X-StageAI-Meshes": str(report["meshes"]), "X-StageAI-Textures": str(report["textures"]),
        "X-StageAI-Extent": ",".join(str(v) for v in report["extent_m"])})


@app.get("/api/projects/{pid}/bundle")
async def get_bundle(pid: str):
    scene = storage.load_scene(pid)
    data = await run_in_threadpool(storage.build_bundle, pid)
    fname = re.sub(r"[^A-Za-z0-9_-]+", "_", scene.name).strip("_") or "room"
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{fname}.stageai"'})


@app.post("/api/import/project")
async def import_project(request: Request):
    data = await read_limited(request.stream(), storage.BUNDLE_MAX_COMPRESSED, "project file (limit 250 MB)")
    pid = await run_in_threadpool(storage.import_bundle, data)
    return project_payload(pid)


# ------------------------------------------------------------ AI designer

@app.get("/api/designer/status")
async def designer_status():
    return await run_in_threadpool(designer.status)


@app.post("/api/designer/chat")
async def designer_chat(req: designer.ChatRequest):
    return await run_in_threadpool(designer.design, req)


@app.get("/api/models")
def models_list():
    return {"models": designer.catalog()}


@app.get("/api/library")
def library_list():
    return {"items": designer.list_library()}


@app.post("/api/library")
async def library_add(request: Request):
    body = await request.json()
    spec = designer.DesignSpec.model_validate(body.get("spec"))
    return designer.save_to_library(spec, str(body.get("prompt") or ""))


@app.delete("/api/library/{item_id}")
def library_delete(item_id: str):
    designer.delete_from_library(item_id)
    return {"ok": True}


def _versioned_index() -> str:
    """index.html with every script and stylesheet URL tagged by a hash of the files, so a browser
    can never run a stale copy of one module next to fresh copies of the others after an update."""
    files = sorted([*STATIC.glob("*.js"), *STATIC.glob("vendor/*.js"), *STATIC.glob("*.css")])
    h = hashlib.sha1()
    for f in files:
        st = f.stat()
        h.update(f"{f.name}:{st.st_mtime_ns}:{st.st_size}".encode())
    v = h.hexdigest()[:10]
    imports = {"three": f"/vendor/three.module.js?v={v}"}
    for f in files:
        if f.suffix == ".js":
            rel = f.relative_to(STATIC).as_posix()
            imports[f"/{rel}"] = f"/{rel}?v={v}"
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = re.sub(r'<script type="importmap">.*?</script>',
                  lambda _: '<script type="importmap">' + json.dumps({"imports": imports}) + "</script>", html, flags=re.S)
    html = html.replace('src="app.js"', f'src="/app.js?v={v}"').replace('href="style.css"', f'href="/style.css?v={v}"')
    return html


@app.get("/")
def index():
    return HTMLResponse(_versioned_index(), headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=STATIC), name="static")
