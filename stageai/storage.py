"""Local project storage: data/<32-hex-id>/, atomic JSON saves, .stageai bundles."""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from .models import PROJECT_ID_RE, Scene, is_safe_asset_name

ROOT = Path(__file__).resolve().parents[1]

BUNDLE_MAX_COMPRESSED = 250 * 1024 * 1024
BUNDLE_MAX_EXPANDED = 500 * 1024 * 1024
BUNDLE_MAX_ENTRIES = 2000
BUNDLE_FORMAT = "stageai-bundle"

# Files that never go into a portable bundle (heavy caches, logs, job state).
BUNDLE_EXCLUDE_PREFIXES = ("worldbuilder", "pipeline.log", "job.json", "export.glb", ".tmp")


class StorageError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "invalid"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def data_dir() -> Path:
    d = Path(os.environ.get("STAGEAI_DATA_DIR", ROOT / "data")).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_project_id() -> str:
    return uuid.uuid4().hex


def project_dir(project_id: str, must_exist: bool = True) -> Path:
    if not PROJECT_ID_RE.match(project_id or ""):
        raise StorageError("Invalid project id.", 404, "not_found")
    d = data_dir() / project_id
    if must_exist and not (d / "scene.json").exists():
        raise StorageError("Project not found.", 404, "not_found")
    return d


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_bytes(path, json.dumps(data, indent=2, allow_nan=False).encode("utf-8"))


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def asset_path(project_id: str, filename: str) -> Path:
    if not is_safe_asset_name(filename):
        raise StorageError("Invalid asset name.", 404, "not_found")
    d = project_dir(project_id)
    p = (d / filename).resolve()
    if p.parent != d.resolve() or not p.is_file():
        raise StorageError("Asset not found.", 404, "not_found")
    return p


def check_assets_exist(d: Path, scene: Scene) -> None:
    missing = sorted(a for a in scene.referenced_assets() if not (d / a).is_file())
    if missing:
        raise StorageError(f"Scene references missing assets: {', '.join(missing[:5])}", 400, "missing_asset")


def create_project(scene: Optional[Scene] = None, project_id: Optional[str] = None) -> str:
    pid = project_id or new_project_id()
    d = project_dir(pid, must_exist=False)
    d.mkdir(parents=True, exist_ok=True)
    scene = scene or Scene()
    meta = read_json(d / "project.json", {}) or {}
    meta.setdefault("created", time.time())
    meta["updated"] = time.time()
    atomic_write_json(d / "project.json", meta)
    atomic_write_json(d / "scene.json", scene.model_dump())
    return pid


def load_scene(project_id: str) -> Scene:
    d = project_dir(project_id)
    data = read_json(d / "scene.json")
    if data is None:
        raise StorageError("Saved scene is unreadable.", 500, "corrupt")
    return Scene.model_validate(data)


def save_scene(project_id: str, scene: Scene) -> None:
    d = project_dir(project_id)
    check_assets_exist(d, scene)
    atomic_write_json(d / "scene.json", scene.model_dump())
    meta = read_json(d / "project.json", {}) or {}
    meta["updated"] = time.time()
    atomic_write_json(d / "project.json", meta)


def project_meta(project_id: str) -> dict:
    return read_json(project_dir(project_id) / "project.json", {}) or {}


def update_project_meta(project_id: str, **fields: Any) -> dict:
    d = project_dir(project_id, must_exist=False)
    meta = read_json(d / "project.json", {}) or {}
    meta.update(fields)
    meta["updated"] = time.time()
    atomic_write_json(d / "project.json", meta)
    return meta


def original_photo(project_id: str) -> Optional[str]:
    name = project_meta(project_id).get("original")
    if name and (project_dir(project_id) / name).is_file():
        return name
    return None


def list_projects() -> list[dict]:
    out = []
    for d in data_dir().iterdir():
        if not d.is_dir() or not PROJECT_ID_RE.match(d.name) or not (d / "scene.json").exists():
            continue
        scene = read_json(d / "scene.json", {}) or {}
        meta = read_json(d / "project.json", {}) or {}
        thumb = None
        for cand in ("thumbnail.png", meta.get("prepared"), scene.get("floor_texture")):
            if cand and (d / cand).is_file():
                thumb = cand
                break
        out.append({
            "id": d.name,
            "name": scene.get("name", "Untitled room"),
            "provenance": scene.get("provenance", "manual"),
            "objects": len(scene.get("objects", [])),
            "room": scene.get("room"),
            "updated": meta.get("updated", d.stat().st_mtime),
            "thumbnail": thumb,
        })
    out.sort(key=lambda p: p["updated"], reverse=True)
    return out


def delete_project(project_id: str) -> None:
    d = project_dir(project_id)
    shutil.rmtree(d)


# ---------------------------------------------------------------- bundles

def _bundle_files(d: Path, scene: Scene, meta: dict) -> list[str]:
    files = set(scene.referenced_assets())
    for key in ("original", "prepared"):
        if meta.get(key) and (d / meta[key]).is_file():
            files.add(meta[key])
    if (d / "thumbnail.png").is_file():
        files.add("thumbnail.png")
    return sorted(f for f in files if not f.startswith(BUNDLE_EXCLUDE_PREFIXES))


def build_bundle(project_id: str) -> bytes:
    d = project_dir(project_id)
    scene = load_scene(project_id)
    check_assets_exist(d, scene)
    meta = project_meta(project_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        manifest = {
            "format": BUNDLE_FORMAT,
            "version": 1,
            "scene_version": scene.version,
            "exported": time.time(),
            "input": {k: meta[k] for k in ("original", "prepared", "original_filename", "original_sha256",
                                          "reconstruct_settings") if k in meta},
        }
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("scene.json", json.dumps(scene.model_dump(), indent=2))
        for name in _bundle_files(d, scene, meta):
            z.write(d / name, name)
    return buf.getvalue()


def import_bundle(data: bytes) -> str:
    if len(data) > BUNDLE_MAX_COMPRESSED:
        raise StorageError("Project file is larger than 250 MB.", 413, "too_large")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise StorageError("Not a valid .stageai project file (it is not a ZIP archive).", 400, "bad_bundle") from e
    with z:
        infos = z.infolist()
        if len(infos) > BUNDLE_MAX_ENTRIES:
            raise StorageError("Project file contains too many entries.", 400, "bad_bundle")
        names: set[str] = set()
        total = 0
        for info in infos:
            n = info.filename
            if info.is_dir():
                raise StorageError("Project file must not contain folders.", 400, "bad_bundle")
            if n in names:
                raise StorageError(f"Project file contains a duplicate entry: {n}", 400, "bad_bundle")
            if n not in ("scene.json", "manifest.json") and not is_safe_asset_name(n):
                raise StorageError(f"Unsafe path in project file: {n!r}", 400, "unsafe_path")
            names.add(n)
            total += info.file_size
            if total > BUNDLE_MAX_EXPANDED:
                raise StorageError("Project file expands to more than 500 MB.", 413, "too_large")
        if "scene.json" not in names:
            raise StorageError("Project file has no scene.json.", 400, "bad_bundle")
        manifest = {}
        if "manifest.json" in names:
            try:
                manifest = json.loads(z.read("manifest.json"))
            except ValueError as e:
                raise StorageError("manifest.json is not valid JSON.", 400, "bad_bundle") from e
            if manifest.get("format") != BUNDLE_FORMAT:
                raise StorageError("This file is not a StageAI project.", 400, "bad_bundle")
        try:
            scene = Scene.model_validate(json.loads(z.read("scene.json")))
        except (ValueError, ValidationError) as e:
            raise StorageError(f"scene.json is invalid: {str(e)[:300]}", 400, "invalid_scene") from e
        missing = sorted(a for a in scene.referenced_assets() if a not in names)
        if missing:
            raise StorageError(f"Project file is missing assets: {', '.join(missing[:5])}", 400, "missing_asset")
        pid = new_project_id()
        d = project_dir(pid, must_exist=False)
        d.mkdir(parents=True)
        try:
            for n in names - {"scene.json", "manifest.json"}:
                written = 0
                with z.open(n) as src, open(d / n, "wb") as dst:
                    while chunk := src.read(1 << 20):
                        written += len(chunk)
                        if written > BUNDLE_MAX_EXPANDED:
                            raise StorageError("Project file entry is too large.", 413, "too_large")
                        dst.write(chunk)
            inp = manifest.get("input", {}) if isinstance(manifest.get("input"), dict) else {}
            meta = {k: v for k, v in inp.items() if k in ("original", "prepared", "original_filename",
                                                            "original_sha256", "reconstruct_settings")}
            for key in ("original", "prepared"):
                if meta.get(key) and not (is_safe_asset_name(str(meta[key])) and (d / meta[key]).is_file()):
                    meta.pop(key)
            meta["created"] = time.time()
            meta["imported_from_bundle"] = True
            atomic_write_json(d / "project.json", meta)
            atomic_write_json(d / "scene.json", scene.model_dump())
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise
    return pid
