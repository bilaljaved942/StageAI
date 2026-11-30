"""Processing pipeline: capabilities/preflight, guided photo layout, GLB
import into projects, the real WorldBuilder subprocess, and the job queue."""
from __future__ import annotations

import json
import math
import os
import platform
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from . import glb, imaging, storage
from .models import JobState, ReconstructRequest, Room, Scene, SceneObject

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_DIR = Path(os.environ.get("STAGEAI_WB_DIR", ROOT / "upstream" / "WorldBuilder")).resolve()
UPSTREAM_COMMIT = "2852e3b6a833465455d625608c9341cc5747374c"
MIN_VRAM_GB = 24.0
WB_TIMEOUT_S = int(os.environ.get("STAGEAI_WB_TIMEOUT", 2 * 3600))
QUEUE_LIMIT = 4

GUIDED_NOTES = [
    "Guided layout: a user-guided rectangular approximation. No AI detection, segmentation or depth "
    "estimation was used.",
    "The floor texture is the photo projected through your four corners, so photographed furniture and "
    "anything blocking the floor is part of the texture.",
    "Hidden surfaces and exact dimensions cannot be recovered from one photo by this method.",
]


# ------------------------------------------------------------------ errors

class JobError(Exception):
    def __init__(self, code: str, message: str, fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.fix = code, message, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "fix": self.fix}


ERROR_FIXES = {
    "unsupported_platform": "Run full AI reconstruction on a Linux x86-64 PC with an NVIDIA GPU. "
                           "Guided layout and GLB import work here.",
    "no_nvidia_gpu": "WorldBuilder's SAM 3 / SAM 3D stages need an NVIDIA CUDA GPU.",
    "insufficient_vram": f"Use a GPU with at least {MIN_VRAM_GB:.0f} GB VRAM (e.g. RTX 3090/4090), or run "
                         "WorldBuilder elsewhere and use 'Import 3D scene'.",
    "missing_environment": "Create the upstream inference environment (docs/GPU.md) and set "
                           "STAGEAI_WB_PYTHON to its python executable.",
    "missing_upstream": "Run setup again to check out WorldBuilder into upstream/WorldBuilder.",
    "missing_weights": "Request access to the gated SAM checkpoints on Hugging Face and download them "
                       "as described in upstream docs/SETUP.md.",
    "missing_dependency": "Install the upstream GPU stack (torch, sam3, sam3d_objects, ...) into the "
                          "STAGEAI_WB_PYTHON environment per upstream docs/SETUP.md.",
    "vlm_failed": "Start the local Qwen VLM server (upstream vlm_server/server.py) and check "
                  "WORLDBUILDER_VLM_URL.",
    "gpu_oom": "Close other GPU programs, set PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True, or try "
               "quality 'medium'. Cards under 24 GB cannot fit SAM 3D.",
    "timeout": "The reconstruction took longer than the time limit. Try fewer objects or 'medium' quality.",
    "missing_meshes": "WorldBuilder finished without a scene GLB. Check pipeline.log in the project folder.",
    "invalid_scale": "The metric scale in layout.json is missing or invalid. Import the GLB manually and "
                     "set metres per unit.",
    "inference_failed": "See pipeline.log in the project folder for the full traceback.",
    "interrupted": "The app stopped while this job was running. Start the processing again.",
}


def classify_failure(log_text: str) -> JobError:
    """Map the tail of an upstream log to an actionable error."""
    t = log_text[-20000:]
    rules = [
        (r"CUDA out of memory|OutOfMemoryError|CUBLAS_STATUS_ALLOC_FAILED", "gpu_oom",
         "The GPU ran out of memory during reconstruction."),
        (r"VLM server (unreachable|reports model not loaded)|Connection refused.*8765", "vlm_failed",
         "The local Qwen VLM detector could not be reached or failed."),
        (r"(sam3\.pt|pipeline\.yaml|checkpoint)[^\n]*(not found|No such file)|No such file[^\n]*(sam3\.pt|"
         r"pipeline\.yaml|checkpoints)", "missing_weights", "Model checkpoints are missing."),
        (r"ModuleNotFoundError|ImportError|No module named", "missing_dependency",
         "A Python dependency of WorldBuilder is missing in the inference environment."),
        (r"Torch not compiled with CUDA|CUDA driver|no CUDA GPUs|cuda is not available", "no_nvidia_gpu",
         "No usable CUDA GPU was found by the inference environment."),
    ]
    for pattern, code, msg in rules:
        if re.search(pattern, t, re.I):
            return JobError(code, msg, ERROR_FIXES[code])
    last = [ln for ln in t.strip().splitlines() if ln.strip()][-1:] or ["unknown error"]
    return JobError("inference_failed", f"WorldBuilder failed: {last[0][:300]}", ERROR_FIXES["inference_failed"])


# ------------------------------------------------------------ capabilities

def _run(cmd: list[str], timeout: float = 8) -> Optional[str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def detect_gpus() -> list[dict]:
    if not shutil.which("nvidia-smi"):
        return []
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version",
                "--format=csv,noheader,nounits"])
    gpus = []
    for line in (out or "").strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 4:
            try:
                gpus.append({"name": parts[0], "vram_total_gb": round(float(parts[1]) / 1024, 1),
                             "vram_free_gb": round(float(parts[2]) / 1024, 1), "driver": parts[3]})
            except ValueError:
                pass
    return gpus


def _upstream_commit() -> Optional[str]:
    head = UPSTREAM_DIR / ".git" / "HEAD"
    try:
        ref = head.read_text().strip()
    except OSError:
        return None
    if ref.startswith("ref:"):
        p = UPSTREAM_DIR / ".git" / ref.split(" ", 1)[1]
        try:
            return p.read_text().strip()
        except OSError:
            return _run(["git", "-C", str(UPSTREAM_DIR), "rev-parse", "HEAD"], 5) or None
    return ref


def wb_python() -> Optional[str]:
    return os.environ.get("STAGEAI_WB_PYTHON") or None


_CAP_CACHE: dict[str, Any] = {}


def _photo3d_ok() -> bool:
    from . import photo3d
    return photo3d.available()[0]


def capabilities(refresh: bool = False) -> dict:
    if not refresh and _CAP_CACHE.get("t", 0) > time.time() - 30:
        return _CAP_CACHE["data"]
    system, machine = platform.system(), platform.machine()
    gpus = detect_gpus()
    nvcc = shutil.which("nvcc")
    nvcc_ver = None
    if nvcc:
        m = re.search(r"release ([\d.]+)", _run([nvcc, "--version"]) or "")
        nvcc_ver = m.group(1) if m else "unknown"
    disk = shutil.disk_usage(storage.data_dir())
    wsl = None
    if system == "Windows":
        wsl = _run(["wsl.exe", "--status"], 8) is not None
    issues: list[dict[str, str]] = []

    def issue(code: str, message: str) -> None:
        issues.append({"code": code, "message": message, "fix": ERROR_FIXES[code]})

    if not (system == "Linux" and machine in ("x86_64", "AMD64")):
        extra = " Apple Silicon cannot run SAM 3 / SAM 3D (CUDA-only)." if system == "Darwin" else ""
        if system == "Windows":
            extra = " Native Windows is not supported upstream; WSL2 is untested upstream and does not add VRAM."
        issue("unsupported_platform", f"Full WorldBuilder inference needs Linux x86-64; this is {system} "
              f"{machine}.{extra}")
    if not gpus:
        issue("no_nvidia_gpu", "No NVIDIA GPU was detected (nvidia-smi not found or no devices).")
    elif max(g["vram_total_gb"] for g in gpus) < MIN_VRAM_GB:
        best = max(gpus, key=lambda g: g["vram_total_gb"])
        issue("insufficient_vram", f"{best['name']} has {best['vram_total_gb']} GB VRAM; WorldBuilder needs "
              f"about {MIN_VRAM_GB:.0f} GB (SAM 3D alone allocates ~19-20 GB).")
    commit = _upstream_commit()
    if not (UPSTREAM_DIR / "main.py").is_file():
        issue("missing_upstream", f"WorldBuilder source not found at {UPSTREAM_DIR}.")
    py = wb_python()
    if not py:
        issue("missing_environment", "STAGEAI_WB_PYTHON is not set (separate inference environment).")
    elif not Path(py).is_file():
        issue("missing_environment", f"STAGEAI_WB_PYTHON points to a missing file: {py}")
    ckpts = {"sam3": UPSTREAM_DIR / "checkpoints" / "sam3.pt",
             "sam3d_objects": UPSTREAM_DIR / "sam3d_objects_repo" / "checkpoints" / "hf" / "pipeline.yaml"}
    missing = [k for k, p in ckpts.items() if not p.is_file()]
    if missing:
        issue("missing_weights", "Missing checkpoints: " + ", ".join(
            str(ckpts[k].relative_to(UPSTREAM_DIR)) for k in missing))
    data = {
        "os": {"system": system, "release": platform.release(), "machine": machine},
        "python": sys.version.split()[0],
        "gpus": gpus,
        "cuda_toolkit": nvcc_ver,
        "apple_silicon": system == "Darwin" and machine == "arm64",
        "wsl": wsl,
        "disk_free_gb": round(disk.free / 1024 ** 3, 1),
        "worldbuilder": {
            "path": str(UPSTREAM_DIR), "present": (UPSTREAM_DIR / "main.py").is_file(),
            "commit": commit, "pinned_commit": UPSTREAM_COMMIT, "matches_pin": commit == UPSTREAM_COMMIT,
            "python": py, "checkpoints": {k: p.is_file() for k, p in ckpts.items()},
            "vlm_url": os.environ.get("WORLDBUILDER_VLM_URL", "http://127.0.0.1:8765"),
        },
        "guided_available": True,
        "photo3d_available": _photo3d_ok(),
        "import_available": True,
        "ai_available": not issues,
        "issues": issues,
    }
    _CAP_CACHE.update(t=time.time(), data=data)
    return data


def preflight(check_runtime: bool = True) -> None:
    """Raise JobError listing every unmet prerequisite for real inference."""
    cap = capabilities(refresh=True)
    issues = list(cap["issues"])
    if not issues and check_runtime:
        py = wb_python()
        probe = _run([py, "-c", "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 3)"], 120)
        if probe is None:
            issues.append({"code": "missing_dependency", "message": "The inference environment cannot import "
                           "torch with CUDA.", "fix": ERROR_FIXES["missing_dependency"]})
        url = cap["worldbuilder"]["vlm_url"]
        try:
            ok = requests.get(f"{url}/health", timeout=3).json().get("ok")
        except (requests.RequestException, ValueError):
            ok = False
        if not ok:
            issues.append({"code": "vlm_failed", "message": f"The local Qwen VLM server is not ready at {url}.",
                           "fix": ERROR_FIXES["vlm_failed"]})
    if issues:
        first = issues[0]
        msg = "Full AI reconstruction is not available on this machine: " + "; ".join(i["message"] for i in issues)
        raise JobError(first["code"], msg, " | ".join(dict.fromkeys(i["fix"] for i in issues)))


# --------------------------------------------------------- project helpers

def _unique_asset(prefix: str, ext: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}{ext}"


def _remove_unreferenced(d: Path, keep: set[str], prefixes: tuple[str, ...]) -> None:
    for p in d.iterdir():
        if p.is_file() and p.name.startswith(prefixes) and p.name not in keep:
            try:
                p.unlink()
            except OSError:
                pass


def _original_bytes(project_id: str) -> bytes:
    name = storage.original_photo(project_id)
    if not name:
        raise JobError("missing_original", "This project has no original photo to process.",
                       "Upload a photo with 'New from photo'.")
    return (storage.project_dir(project_id) / name).read_bytes()


def scene_from_import(res: glb.ImportResult, asset: str, name: str, provenance: str,
                      room: Optional[Room] = None, evidence: str = "") -> Scene:
    width, height, depth = res.room
    objects = []
    for i, m in enumerate(sorted(res.meshes, key=lambda m: (not m.structure, m.mesh_name))):
        objects.append(SceneObject(
            id=f"m{i + 1}", name=m.name[:120], kind="structure" if m.structure else "imported",
            group="structure" if m.structure else "imported", position=m.position, rotation=0,
            dimensions=m.dimensions, base_dimensions=m.dimensions, color=None, asset=asset,
            mesh_name=m.mesh_name, evidence=evidence))
    room_model = Room(width=min(max(width, 1.0), 50.0), depth=min(max(depth, 1.0), 50.0),
                      height=min(max(height, 1.8), 10.0), source="estimated")
    warnings = list(res.notes)
    if room is not None and room.source == "user-measured":
        sx, sy, sz = room.width / max(width, 1e-6), room.height / max(height, 1e-6), room.depth / max(depth, 1e-6)
        for o in objects:
            o.position = [o.position[0] * sx, o.position[1] * sy, o.position[2] * sz]
            o.dimensions = [o.dimensions[0] * sx, o.dimensions[1] * sy, o.dimensions[2] * sz]
        room_model = room
        warnings.append("Scene bounds were calibrated to your measured room size. Individual object shapes "
                        "and hidden surfaces are still estimated.")
    return Scene(name=name, room=room_model, shell=False, floor_texture=None, objects=objects,
                 warnings=warnings[:100], provenance=provenance)


def import_glb_project(data: bytes, scale: float, name: str) -> str:
    res = glb.import_glb(data, scale)
    pid = storage.new_project_id()
    d = storage.project_dir(pid, must_exist=False)
    d.mkdir(parents=True)
    asset = _unique_asset("imported", ".glb")
    storage.atomic_write_bytes(d / asset, res.glb)
    scene = scene_from_import(res, asset, name, "imported-glb",
                              evidence="Imported mesh; geometry from the source GLB")
    scene.warnings.insert(0, f"Imported GLB at {scale:g} metres per source unit "
                             f"({len(res.meshes)} meshes, {res.textures} textures).")
    scene.settings["import"] = {"scale": scale, "triangles": res.triangles, "textures": res.textures}
    storage.create_project(scene, pid)
    storage.update_project_meta(pid, source_glb_scale=scale)
    return pid


# ------------------------------------------------------------- guided job

def run_guided(project_id: str, req: ReconstructRequest, progress: Callable[[str, float, str], None]) -> None:
    progress("preparing", 0.15, "Preparing photo")
    data = _original_bytes(project_id)
    try:
        im = imaging.prepare_image(data, req.rotation, req.crop)
    except imaging.ImageError as e:
        raise JobError(e.code, e.message, "Adjust the crop or rotation and try again.") from e
    progress("projecting", 0.45, "Projecting the floor")
    try:
        corners = imaging.validate_corners(req.corners)
    except imaging.ImageError as e:
        raise JobError(e.code, e.message, "Drag the four numbered corners onto the floor.") from e
    floor = imaging.project_floor(im, corners)
    wall = imaging.sample_wall_color(im, corners)
    progress("building", 0.75, "Building the room")
    d = storage.project_dir(project_id)
    prepared = _unique_asset("prepared", ".jpg")
    floor_name = _unique_asset("floor", ".png")
    storage.atomic_write_bytes(d / prepared, imaging.encode_jpeg(im))
    storage.atomic_write_bytes(d / floor_name, imaging.encode_png(floor))
    storage.atomic_write_bytes(d / "thumbnail.png", imaging.thumbnail_png(im))
    old = storage.load_scene(project_id)
    keep = [o for o in old.objects if o.asset is None and o.group != "structure"] if old.shell else []
    notes = list(GUIDED_NOTES)
    notes.append("Room dimensions were measured by you." if req.room.source == "user-measured"
                 else "Room dimensions are estimates. Enter measured values if you know them.")
    scene = Scene(name=req.name or old.name, room=req.room, room_type=req.room_type, shell=True,
                  floor_texture=floor_name, wall_color=wall, objects=keep,
                  camera=old.camera, settings={**old.settings, "ceiling": req.ceiling},
                  warnings=notes, provenance="guided-photo-projection")
    storage.save_scene(project_id, scene)
    storage.update_project_meta(project_id, prepared=prepared,
                                reconstruct_settings=req.model_dump(exclude={"name"}))
    _remove_unreferenced(d, {floor_name, prepared}, ("floor-", "prepared-", "surf-"))
    progress("done", 1.0, "Room ready")


def run_photo3d(project_id: str, req: ReconstructRequest, progress: Callable[[str, float, str], None]) -> None:
    """AI room from one photo of an empty room (MoGe-2 depth + SegFormer labels, see photo3d.py)."""
    from . import photo3d
    ok, why = photo3d.available()
    if not ok:
        raise JobError("photo3d_unavailable", "The AI room models aren't installed.",
                       "Run: .venv/bin/pip install -r requirements-photo3d.txt")
    progress("preparing", 0.1, "Preparing photo")
    data = _original_bytes(project_id)
    try:
        im = imaging.prepare_image(data, req.rotation, req.crop)
    except imaging.ImageError as e:
        raise JobError(e.code, e.message, "Adjust the crop or rotation and try again.") from e
    progress("depth", 0.3, "Measuring the room (AI depth + labels)")
    measured = req.room.height if req.room.source == "user-measured" else None
    try:
        fit = photo3d.reconstruct(im, measured_height=measured)
    except photo3d.Photo3DError as e:
        raise JobError(e.code, e.message, e.fix or "Try a wider photo of the empty room, taken from standing height.") from e
    progress("building", 0.8, "Building walls, floor and ceiling")
    d = storage.project_dir(project_id)
    prepared = _unique_asset("prepared", ".jpg")
    storage.atomic_write_bytes(d / prepared, imaging.encode_jpeg(im))
    storage.atomic_write_bytes(d / "thumbnail.png", imaging.thumbnail_png(im))
    names = {}
    for surf, tex in fit.textures.items():
        names[surf] = _unique_asset(f"surf-{surf}", ".jpg")
        storage.atomic_write_bytes(d / names[surf], imaging.encode_jpeg(tex, quality=90))
    old = storage.load_scene(project_id)
    keep = [o for o in old.objects if o.asset is None and o.group != "structure"] if old.shell else []
    room = Room(width=round(fit.width, 3), depth=round(fit.depth, 3), height=round(fit.height, 3),
                source="user-measured" if fit.height_source == "measured" else "estimated")
    scene = Scene(name=req.name or old.name, room=room, room_type=req.room_type, shell=True,
                  floor_texture=names["floor"], ceiling_texture=names["ceiling"],
                  wall_textures={k: names[k] for k in ("back", "front", "left", "right")},
                  openings=fit.openings[:40], wall_color=fit.wall_color, objects=keep,
                  camera={**old.camera, "photo": fit.camera},
                  settings={**old.settings, "ceiling": req.ceiling, "photo_view": True,
                            "estimated_surfaces": fit.estimated, "coverage": fit.coverage},
                  warnings=fit.warnings[:10], provenance="photo-3d")
    storage.save_scene(project_id, scene)
    storage.update_project_meta(project_id, prepared=prepared,
                                reconstruct_settings=req.model_dump(exclude={"name"}))
    _remove_unreferenced(d, set(names.values()) | {prepared}, ("floor-", "prepared-", "surf-"))
    progress("done", 1.0, "Room ready")


# --------------------------------------------------------- worldbuilder job

WB_STAGES = [  # (artifact relative to output dir, stage, progress, message)
    ("detected_objects.json", "segmenting", 0.25, "Objects detected (Qwen VLM); segmenting with SAM 3"),
    ("segmentation_results.json", "reconstructing", 0.4, "Masks ready; reconstructing meshes with SAM 3D"),
    ("3d_models/layout.json", "assembling", 0.8, "Fitting room layout and placing objects"),
    ("scene.glb", "exporting", 0.9, "Exporting the scene"),
    ("scene_lite.glb", "importing", 0.95, "Importing the scene into the editor"),
]


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def run_worldbuilder(project_id: str, req: ReconstructRequest, progress: Callable[[str, float, str], None],
                     skip_preflight: bool = False, timeout: Optional[int] = None) -> None:
    if not skip_preflight:
        preflight()
    data = _original_bytes(project_id)
    try:
        im = imaging.prepare_image(data, req.rotation, req.crop)
    except imaging.ImageError as e:
        raise JobError(e.code, e.message, "Adjust the crop or rotation and try again.") from e
    d = storage.project_dir(project_id)
    prepared = _unique_asset("prepared", ".jpg")
    storage.atomic_write_bytes(d / prepared, imaging.encode_jpeg(im))
    storage.atomic_write_bytes(d / "thumbnail.png", imaging.thumbnail_png(im))
    storage.update_project_meta(project_id, prepared=prepared)
    out = d / "worldbuilder"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    log_path = d / "pipeline.log"
    py = wb_python() or sys.executable
    cmd = [py, str(ROOT / "scripts" / "wb_worker.py"), "--upstream", str(UPSTREAM_DIR),
           "--image", str(d / prepared), "--output", str(out), "--quality", req.quality]
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "WORLDBUILDER_DETECTOR": "qwen"}
    progress("detecting", 0.08, "Detecting objects with the local Qwen VLM")
    limit = timeout or WB_TIMEOUT_S
    start = time.time()
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"$ {' '.join(cmd)}\n")
        log.flush()
        kwargs: dict[str, Any] = {"start_new_session": True} if os.name == "posix" else \
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}  # type: ignore[attr-defined]
        try:
            proc = subprocess.Popen(cmd, cwd=str(UPSTREAM_DIR), stdout=log, stderr=subprocess.STDOUT,
                                    env=env, **kwargs)
        except OSError as e:
            raise JobError("missing_environment", f"Could not start the inference interpreter: {e}",
                           ERROR_FIXES["missing_environment"]) from e
        reached = -1
        while proc.poll() is None:
            if time.time() - start > limit:
                _kill_tree(proc)
                proc.wait(timeout=30)
                raise JobError("timeout", f"WorldBuilder did not finish within {limit // 60} minutes; "
                               "the worker was stopped.", ERROR_FIXES["timeout"])
            for i, (art, stage, frac, msg) in enumerate(WB_STAGES):
                if i > reached and (out / art).exists():
                    reached = i
                    progress(stage, frac, msg)
            time.sleep(1.0)
    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise classify_failure(log_text)
    glb_path = next((out / n for n in ("scene_lite.glb", "scene.glb") if (out / n).is_file()), None)
    if glb_path is None:
        raise JobError("missing_meshes", "WorldBuilder finished but produced no scene GLB.",
                       ERROR_FIXES["missing_meshes"])
    scale = glb.read_metric_scale(out / "3d_models" / "layout.json")
    if scale is None:
        raise JobError("invalid_scale", "WorldBuilder's layout.json has no valid estimated_metric_scale.",
                       ERROR_FIXES["invalid_scale"])
    progress("importing", 0.96, "Importing the reconstructed scene")
    try:
        res = glb.import_glb(glb_path.read_bytes(), scale)
    except glb.GLBError as e:
        raise JobError("missing_meshes" if e.code == "no_meshes" else "inference_failed",
                       f"The reconstructed GLB could not be imported: {e.message}",
                       ERROR_FIXES["missing_meshes"]) from e
    asset = _unique_asset("imported", ".glb")
    storage.atomic_write_bytes(d / asset, res.glb)
    old = storage.load_scene(project_id)
    scene = scene_from_import(res, asset, req.name or old.name, "worldbuilder", room=req.room,
                              evidence="Reconstructed by WorldBuilder (Qwen3-VL + SAM 3 + SAM 3D)")
    scene.room_type = req.room_type
    scene.warnings.insert(0, f"Reconstructed with WorldBuilder ({req.quality} quality); metric scale "
                             f"{scale:.4g} from layout.json.")
    rr = storage.read_json(out / "reconstruction_results.json", {}) or {}
    failed = rr.get("failed", []) if isinstance(rr, dict) else []
    if failed:
        labels = [str(f.get("label") or f.get("name") or f.get("id")) if isinstance(f, dict) else str(f)
                  for f in failed][:20]
        scene.warnings.append(f"{len(failed)} object(s) could not be reconstructed: {', '.join(labels)}. "
                              "Add replacements from the furniture library.")
    scene.settings["worldbuilder"] = {"scale": scale, "quality": req.quality, "glb": glb_path.name}
    storage.save_scene(project_id, scene)
    storage.update_project_meta(project_id, reconstruct_settings=req.model_dump(exclude={"name"}))
    _remove_unreferenced(d, {asset}, ("imported-",))
    progress("done", 1.0, "Reconstruction imported")


# ---------------------------------------------------------------- job queue

class QueueFull(Exception):
    pass


class JobBusy(Exception):
    pass


class JobManager:
    def __init__(self, limit: int = QUEUE_LIMIT):
        self.q: "queue.Queue[tuple[JobState, ReconstructRequest]]" = queue.Queue(maxsize=limit)
        self.lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None
        self.runners: dict[str, Callable] = {"guided": run_guided, "photo3d": run_photo3d, "worldbuilder": run_worldbuilder}

    def start(self) -> None:
        self.recover()
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._loop, name="stageai-jobs", daemon=True)
            self.thread.start()

    def recover(self) -> None:
        """Jobs that were queued/running when the app stopped are interrupted."""
        for d in storage.data_dir().iterdir():
            jp = d / "job.json"
            job = storage.read_json(jp) if jp.is_file() else None
            if isinstance(job, dict) and job.get("status") in ("queued", "running"):
                job.update(status="interrupted", stage="interrupted", updated=time.time(),
                           message="Interrupted by an app restart",
                           error={"code": "interrupted", "message": "The app stopped before this job finished.",
                                  "fix": ERROR_FIXES["interrupted"]})
                storage.atomic_write_json(jp, job)

    def _save(self, job: JobState) -> None:
        job.updated = time.time()
        storage.atomic_write_json(storage.project_dir(job.project_id, must_exist=False) / "job.json",
                                  job.model_dump())

    def get(self, project_id: str) -> Optional[dict]:
        return storage.read_json(storage.project_dir(project_id) / "job.json")

    def submit(self, project_id: str, req: ReconstructRequest) -> JobState:
        with self.lock:
            cur = self.get(project_id)
            if cur and cur.get("status") in ("queued", "running"):
                raise JobBusy()
            job = JobState(id=uuid.uuid4().hex, project_id=project_id, mode=req.mode, created=time.time(),
                           message="Waiting in queue")
            try:
                self.q.put_nowait((job, req))
            except queue.Full as e:
                raise QueueFull() from e
            self._save(job)
            return job

    def _loop(self) -> None:
        while True:
            job, req = self.q.get()
            try:
                self.execute(job, req)
            finally:
                self.q.task_done()

    def execute(self, job: JobState, req: ReconstructRequest) -> JobState:
        job.status, job.stage, job.progress, job.message = "running", "starting", 0.02, "Starting"
        self._save(job)

        def progress(stage: str, frac: float, msg: str) -> None:
            job.stage, job.progress, job.message = stage, round(frac, 3), msg
            self._save(job)

        try:
            self.runners[req.mode](job.project_id, req, progress)
            job.status, job.progress = "done", 1.0
        except JobError as e:
            job.status, job.error, job.message = "failed", e.as_dict(), e.message
        except storage.StorageError as e:
            job.status, job.error, job.message = "failed", {"code": e.code, "message": e.message, "fix": ""}, e.message
        except Exception as e:  # never leave a job 'running'
            traceback.print_exc()
            job.status = "failed"
            job.error = {"code": "internal_error", "message": f"Unexpected error: {str(e)[:300]}",
                         "fix": "Check the terminal output; your saved scene was not changed."}
            job.message = job.error["message"]
        self._save(job)
        return job


def is_finite_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(v)


def job_snapshot(state: Optional[dict]) -> dict:
    return state or {"status": "none"}


def write_input_meta(project_id: str, filename: str, data: bytes, info: imaging.UploadInfo) -> str:
    import hashlib
    d = storage.project_dir(project_id, must_exist=False)
    name = f"original{info.ext}"
    storage.atomic_write_bytes(d / name, data)
    storage.update_project_meta(project_id, original=name, original_filename=filename[:200],
                                original_sha256=hashlib.sha256(data).hexdigest(),
                                original_size=[info.width, info.height])
    return name


def dumps(obj: Any) -> str:
    return json.dumps(obj, allow_nan=False)
