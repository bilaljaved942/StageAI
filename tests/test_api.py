"""API and pipeline tests. Run: python -m pytest -q

Tests that need the downloaded WorldBuilder demo fixture are skipped when it
is missing (python scripts/fetch_test_scene.py). Error tests say whether the
failure is *real/induced* (an actual process or file) or *mocked* (text only).
"""
from __future__ import annotations

import io
import json
import math
import os
import stat
import struct
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image

from stageai import glb, imaging, pipeline, storage
from stageai.models import ReconstructRequest, Scene
from stageai.server import app

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "worldbuilder-demo"
needs_fixture = pytest.mark.skipif(not (FIX / "scene_lite.glb").exists(),
                                   reason="run scripts/fetch_test_scene.py to download the demo fixture")
ORIGIN = {"Origin": "http://testserver"}
CORNERS = [[0.2, 0.5], [0.8, 0.5], [0.95, 0.95], [0.05, 0.95]]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


# ------------------------------------------------------------------ helpers

def img_bytes(fmt="JPEG", size=(320, 240), color=(120, 140, 160), **kw) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt, **kw)
    return buf.getvalue()


def quadrant_image(w=400, h=300) -> Image.Image:
    """TL red, TR green, BR blue, BL yellow."""
    a = np.zeros((h, w, 3), np.uint8)
    a[: h // 2, : w // 2] = (255, 0, 0)
    a[: h // 2, w // 2:] = (0, 255, 0)
    a[h // 2:, w // 2:] = (0, 0, 255)
    a[h // 2:, : w // 2] = (255, 255, 0)
    return Image.fromarray(a)


def upload(client, data: bytes, name="room.jpg"):
    return client.post("/api/projects/upload", files={"file": (name, data, "application/octet-stream")},
                       data={"name": "Test room"}, headers=ORIGIN)


def wait_job(client, pid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/projects/{pid}/job").json()
        if j.get("status") in ("done", "failed", "interrupted"):
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def make_glb(scene: trimesh.Scene) -> bytes:
    return scene.export(file_type="glb")


def box_scene(n=2, size=1.0) -> trimesh.Scene:
    s = trimesh.Scene()
    for i in range(n):
        m = trimesh.creation.box(extents=[size, size, size])
        m.apply_translation([i * 2 * size, size / 2, 0])
        s.add_geometry(m, node_name=f"box_{i}", geom_name=f"box_{i}")
    return s


def raw_glb(gltf: dict, bin_chunk: bytes = b"", length_override=None, version=2) -> bytes:
    js = json.dumps(gltf).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js
    if bin_chunk:
        bin_chunk += b"\0" * ((4 - len(bin_chunk) % 4) % 4)
        body += struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    total = 12 + len(body)
    return struct.pack("<4sII", b"glTF", version, length_override or total) + body


def triangle_glb(positions: np.ndarray) -> bytes:
    pos = positions.astype(np.float32).tobytes()
    idx = np.array([0, 1, 2], np.uint16).tobytes() + b"\0\0"
    data = pos + idx
    gltf = {"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "scene": 0,
            "nodes": [{"mesh": 0, "name": "tri"}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
            "buffers": [{"byteLength": len(data)}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos)},
                            {"buffer": 0, "byteOffset": len(pos), "byteLength": 6}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                           "min": [0, 0, 0], "max": [1, 1, 0]},
                          {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"}]}
    return raw_glb(gltf, data)


# ------------------------------------------------------------------ basics

def test_health_and_capabilities(client):
    assert client.get("/api/health").json()["ok"] is True
    cap = client.get("/api/capabilities").json()
    assert cap["guided_available"] and cap["import_available"]
    assert {"os", "gpus", "worldbuilder", "issues", "ai_available"} <= set(cap)
    if not cap["ai_available"]:
        assert cap["issues"] and all({"code", "message", "fix"} <= set(i) for i in cap["issues"])


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "StageAI" in r.text and "importmap" in r.text
    assert client.get("/vendor/three.module.js").status_code == 200


# ------------------------------------------------------------------ uploads

@pytest.mark.parametrize("name,fmt", [("a.jpg", "JPEG"), ("b.jpeg", "JPEG"), ("c.png", "PNG"), ("d.webp", "WEBP")])
def test_accepted_formats_preserved_byte_for_byte(client, name, fmt):
    data = img_bytes(fmt)
    r = upload(client, data, name)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    p = client.get(f"/api/projects/{pid}").json()
    assert p["has_original"] is True
    assert client.get(f"/api/projects/{pid}/assets/{p['original']}").content == data


@pytest.mark.parametrize("case", ["gif", "renamed", "truncated", "too_small", "empty", "garbage", "bomb", "too_big"])
def test_rejected_uploads(client, case):
    if case == "gif":
        data, name, code = img_bytes("GIF"), "x.gif", "unsupported_type"
    elif case == "renamed":
        data, name, code = img_bytes("PNG"), "x.jpg", "format_mismatch"
    elif case == "truncated":
        full = img_bytes("JPEG", size=(800, 600), color=(10, 200, 30), quality=95)
        a = np.random.default_rng(0).integers(0, 255, (600, 800, 3), dtype=np.uint8)
        buf = io.BytesIO(); Image.fromarray(a).save(buf, "JPEG"); full = buf.getvalue()
        data, name, code = full[: len(full) // 2], "x.jpg", "truncated"
    elif case == "too_small":
        data, name, code = img_bytes("PNG", size=(40, 40)), "x.png", "too_small"
    elif case == "empty":
        data, name, code = b"", "x.jpg", "empty_file"
    elif case == "garbage":
        data, name, code = b"not an image at all" * 10, "x.png", "not_an_image"
    elif case == "bomb":  # 6000 x 6000 = 36 MP, tiny file
        buf = io.BytesIO(); Image.new("L", (6000, 6000)).save(buf, "PNG"); data = buf.getvalue()
        name, code = "x.png", "too_many_pixels"
    else:
        data, name, code = b"\xff\xd8" + b"0" * (25 * 1024 * 1024), "x.jpg", "too_large"
    before = set(os.listdir(storage.data_dir()))
    r = upload(client, data, name)
    assert r.status_code in (400, 413), r.text
    assert r.json()["error"]["code"] == code
    assert set(os.listdir(storage.data_dir())) == before  # nothing saved for rejected uploads


def test_exif_rotation_crop_order():
    im = quadrant_image(400, 300)
    exif = Image.Exif(); exif[0x0112] = 6  # stored image must be rotated 90 CW to display
    buf = io.BytesIO(); im.transpose(Image.Transpose.ROTATE_90).save(buf, "JPEG", exif=exif, quality=95)
    # EXIF 6 + stored ROTATE_90 -> displays as the original quadrant image
    shown = imaging.prepare_image(buf.getvalue(), 0, (0, 0, 1, 1))
    assert shown.size == (400, 300)
    px = lambda im, x, y: np.array(im.getpixel((x, y)))  # noqa: E731
    assert np.allclose(px(shown, 20, 20), (255, 0, 0), atol=40)
    # clockwise 90: top-left becomes yellow (old bottom-left); then crop the left half
    rot = imaging.prepare_image(buf.getvalue(), 90, (0, 0, 0.5, 1))
    assert rot.size == (150, 400)
    assert np.allclose(px(rot, 10, 10), (255, 255, 0), atol=40)
    assert np.allclose(px(rot, 10, 390), (0, 0, 255), atol=40)
    with pytest.raises(imaging.ImageError):
        imaging.prepare_image(img_bytes(size=(100, 100)), 0, (0, 0, 0.2, 0.2))  # 20 px < 32


def test_crop_request_validation():
    with pytest.raises(ValueError):
        ReconstructRequest(crop=[0, 0, 0.05, 1])
    with pytest.raises(ValueError):
        ReconstructRequest(rotation=45)
    with pytest.raises(ValueError):
        ReconstructRequest(crop=[0.5, 0, 0.4, 1])


# ------------------------------------------------------------------ geometry

@pytest.mark.parametrize("corners,ok", [
    (CORNERS, True),
    ([[0.2, 0.5], [0.95, 0.95], [0.8, 0.5], [0.05, 0.95]], False),   # bow-tie
    ([[0.8, 0.5], [0.2, 0.5], [0.05, 0.95], [0.95, 0.95]], False),   # mirrored order
    ([[0.2, 0.5], [0.8, 0.5], [0.5, 0.6], [0.05, 0.95]], False),     # concave
    ([[0.5, 0.5], [0.52, 0.5], [0.52, 0.52], [0.5, 0.52]], False),   # tiny
    ([[0.2, 0.5], [0.8, 0.5], [1.2, 0.95], [0.05, 0.95]], False),    # outside
    ([[float("nan"), 0.5], [0.8, 0.5], [0.95, 0.95], [0.05, 0.95]], False),
])
def test_corner_validation(corners, ok):
    if ok:
        imaging.validate_corners(corners)
    else:
        with pytest.raises(imaging.ImageError):
            imaging.validate_corners(corners)


def test_homography_orientation():
    im = quadrant_image(400, 300)
    tex = imaging.project_floor(im, [(0, 0), (1, 0), (1, 1), (0, 1)], size=64)
    a = np.asarray(tex)
    assert np.allclose(a[4, 4], (255, 0, 0), atol=30)       # back-left  <- photo top-left
    assert np.allclose(a[4, 59], (0, 255, 0), atol=30)      # back-right <- photo top-right
    assert np.allclose(a[59, 59], (0, 0, 255), atol=30)     # front-right
    assert np.allclose(a[59, 4], (255, 255, 0), atol=30)    # front-left
    # a perspective quad: inner trapezoid maps its corners exactly
    c = imaging.perspective_coeffs((768, 768), [(100, 120), (300, 120), (390, 290), (10, 290)])
    a_, b_, c_, d_, e_, f_, g_, h_ = c
    for (x, y), (X, Y) in [((0, 0), (100, 120)), ((768, 768), (390, 290))]:
        w = g_ * x + h_ * y + 1
        assert math.isclose((a_ * x + b_ * y + c_) / w, X, abs_tol=1e-6)
        assert math.isclose((d_ * x + e_ * y + f_) / w, Y, abs_tol=1e-6)


@needs_fixture
def test_guided_processing_real_photo(client):
    data = (FIX / "living-room-photo.jpg").read_bytes()
    pid = upload(client, data, "living-room-photo.jpg").json()["id"]
    body = {"mode": "guided", "rotation": 0, "crop": [0, 0, 1, 1], "corners": [[0.22, 0.55], [0.78, 0.55], [0.98, 0.95], [0.03, 0.95]],
            "room": {"width": 5.5, "depth": 4.5, "height": 2.7, "source": "estimated"}, "room_type": "living"}
    r = client.post(f"/api/projects/{pid}/reconstruct", json=body, headers=ORIGIN)
    assert r.status_code == 200, r.text
    job = wait_job(client, pid)
    assert job["status"] == "done", job
    p = client.get(f"/api/projects/{pid}").json()
    s = p["scene"]
    assert s["provenance"] == "guided-photo-projection" and s["shell"] is True
    assert s["objects"] == []  # no invented detections
    assert any("No AI detection" in w for w in s["warnings"])
    tex = client.get(f"/api/projects/{pid}/assets/{s['floor_texture']}")
    assert Image.open(io.BytesIO(tex.content)).size == (768, 768)
    assert s["wall_color"].startswith("#")
    # original kept byte-for-byte; settings remembered for reprocessing
    assert client.get(f"/api/projects/{pid}/assets/{p['original']}").content == data
    assert p["reconstruct_settings"]["corners"] == body["corners"]
    # reprocess with different settings keeps manually added furniture
    s["objects"] = [{"id": "sofa1", "name": "Sofa", "kind": "sofa", "group": "furniture", "position": [0, 0, 0],
                     "rotation": 0, "dimensions": [2, 0.85, 0.9], "color": "#7d8a86"}]
    assert client.put(f"/api/projects/{pid}", json={"scene": s}, headers=ORIGIN).status_code == 200
    body["rotation"] = 0; body["crop"] = [0, 0.1, 1, 1]
    client.post(f"/api/projects/{pid}/reconstruct", json=body, headers=ORIGIN)
    assert wait_job(client, pid)["status"] == "done"
    s2 = client.get(f"/api/projects/{pid}").json()["scene"]
    assert [o["id"] for o in s2["objects"]] == ["sofa1"] and s2["floor_texture"] != s["floor_texture"]
    assert not (storage.project_dir(pid) / s["floor_texture"]).exists()  # stale texture removed


def test_guided_rejects_bad_corners(client):
    pid = upload(client, img_bytes()).json()["id"]
    r = client.post(f"/api/projects/{pid}/reconstruct", json={"mode": "guided", "corners": [[0, 0], [1, 1], [1, 0], [0, 1]]}, headers=ORIGIN)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_corners"


# ------------------------------------------------------------------ jobs

def test_job_queue_bounds_and_recovery(tmp_path, monkeypatch):
    mgr = pipeline.JobManager(limit=1)  # thread not started: jobs stay queued
    a = storage.create_project(Scene(name="a"))
    b = storage.create_project(Scene(name="b"))
    mgr.submit(a, ReconstructRequest(corners=CORNERS))
    with pytest.raises(pipeline.JobBusy):
        mgr.submit(a, ReconstructRequest(corners=CORNERS))
    with pytest.raises(pipeline.QueueFull):
        mgr.submit(b, ReconstructRequest(corners=CORNERS))
    assert storage.read_json(storage.project_dir(a) / "job.json")["status"] == "queued"  # durable
    mgr.recover()  # simulated restart
    j = storage.read_json(storage.project_dir(a) / "job.json")
    assert j["status"] == "interrupted" and j["error"]["code"] == "interrupted"


def test_job_failure_keeps_scene_and_reports(client):
    pid = storage.create_project(Scene(name="no photo"))
    r = client.post(f"/api/projects/{pid}/reconstruct", json={"mode": "guided", "corners": CORNERS}, headers=ORIGIN)
    assert r.status_code == 400 and r.json()["error"]["code"] == "missing_original"


def test_worldbuilder_preflight_blocks_unsupported_hardware(client):
    """Real: preflight against this machine's actual hardware."""
    cap = pipeline.capabilities(refresh=True)
    if cap["ai_available"]:
        pytest.skip("this machine meets the WorldBuilder prerequisites")
    pid = upload(client, img_bytes()).json()["id"]
    r = client.post(f"/api/projects/{pid}/reconstruct", json={"mode": "worldbuilder"}, headers=ORIGIN)
    assert r.status_code == 409
    e = r.json()["error"]
    assert e["code"] == cap["issues"][0]["code"] and e["fix"]
    for i in cap["issues"]:
        assert i["message"].split(" ")[0] in e["message"]  # every unmet prerequisite is listed


@pytest.mark.parametrize("log,code", [  # mocked: classification of log text only
    ("torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB", "gpu_oom"),
    ("RuntimeError: VLM server unreachable at http://127.0.0.1:8765.", "vlm_failed"),
    ("FileNotFoundError: checkpoints/sam3.pt not found", "missing_weights"),
    ("ModuleNotFoundError: No module named 'sam3'", "missing_dependency"),
    ("AssertionError: Torch not compiled with CUDA enabled", "no_nvidia_gpu"),
    ("ValueError: something odd", "inference_failed"),
])
def test_failure_classification_mocked(log, code):
    e = pipeline.classify_failure("Traceback...\n" + log)
    assert e.code == code and e.fix


def _stub_interpreter(tmp_path: Path, body: str) -> str:
    p = tmp_path / "fake-python"
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def _wb_project():
    pid = storage.create_project(Scene(name="keep me", objects=[]))
    storage.atomic_write_bytes(storage.project_dir(pid) / "original.jpg", img_bytes())
    storage.update_project_meta(pid, original="original.jpg")
    return pid


def test_worldbuilder_real_subprocess_vlm_failure(monkeypatch):
    """Real/induced: run upstream main.process_image through scripts/wb_worker.py
    with the editor interpreter; no local VLM server runs, so stage 1 fails for real."""
    monkeypatch.setenv("WORLDBUILDER_VLM_URL", "http://127.0.0.1:9")  # closed port
    monkeypatch.setenv("STAGEAI_WB_PYTHON", sys.executable)
    pid = _wb_project()
    before = storage.load_scene(pid).model_dump()
    with pytest.raises(pipeline.JobError) as ei:
        pipeline.run_worldbuilder(pid, ReconstructRequest(mode="worldbuilder"), lambda *a: None,
                                  skip_preflight=True, timeout=300)
    assert ei.value.code in ("vlm_failed", "missing_dependency"), ei.value.message
    log = (storage.project_dir(pid) / "pipeline.log").read_text()
    assert "Processing:" in log or "No module named" in log  # upstream really started
    assert storage.load_scene(pid).model_dump() == before


@pytest.mark.skipif(os.name != "posix", reason="uses a /bin/sh stub interpreter")
def test_worldbuilder_timeout_kills_worker(tmp_path, monkeypatch):
    """Induced with a stub interpreter that never finishes."""
    monkeypatch.setenv("STAGEAI_WB_PYTHON", _stub_interpreter(tmp_path, "sleep 60"))
    pid = _wb_project()
    t0 = time.time()
    with pytest.raises(pipeline.JobError) as ei:
        pipeline.run_worldbuilder(pid, ReconstructRequest(mode="worldbuilder"), lambda *a: None,
                                  skip_preflight=True, timeout=2)
    assert ei.value.code == "timeout" and time.time() - t0 < 20


@pytest.mark.skipif(os.name != "posix", reason="uses a /bin/sh stub interpreter")
def test_worldbuilder_requires_real_glb(tmp_path, monkeypatch):
    """Induced: a 'successful' exit without a scene GLB is not completion."""
    monkeypatch.setenv("STAGEAI_WB_PYTHON", _stub_interpreter(tmp_path, "exit 0"))
    pid = _wb_project()
    with pytest.raises(pipeline.JobError) as ei:
        pipeline.run_worldbuilder(pid, ReconstructRequest(mode="worldbuilder"), lambda *a: None, skip_preflight=True)
    assert ei.value.code == "missing_meshes"


@needs_fixture
@pytest.mark.skipif(os.name != "posix", reason="uses a /bin/sh stub interpreter")
def test_worldbuilder_success_path_with_recorded_outputs(tmp_path, monkeypatch):
    """Stubbed inference: the interpreter copies the real demo artifacts
    (scene_lite.glb + layout scale) into the output dir, exercising artifact
    progress, metric-scale import and measured calibration. Not real inference."""
    lay = {"estimated_metric_scale": json.loads((FIX / "layout.json").read_text())["estimated_metric_scale"]}
    (tmp_path / "layout.json").write_text(json.dumps(lay))
    script = (f'out=""; while [ $# -gt 0 ]; do [ "$1" = "--output" ] && out="$2"; shift; done\n'
              f'mkdir -p "$out/3d_models"; cp "{tmp_path}/layout.json" "$out/3d_models/layout.json"\n'
              f'echo "{{\\"objects\\": [], \\"failed\\": [{{\\"label\\": \\"lamp\\"}}]}}" > "$out/reconstruction_results.json"\n'
              f'cp "{FIX}/scene_lite.glb" "$out/scene_lite.glb"')
    monkeypatch.setenv("STAGEAI_WB_PYTHON", _stub_interpreter(tmp_path, script))
    pid = _wb_project()
    stages = []
    room = {"width": 6.0, "depth": 6.5, "height": 2.7, "source": "user-measured"}
    pipeline.run_worldbuilder(pid, ReconstructRequest(mode="worldbuilder", room=room), lambda s, f, m: stages.append(s),
                              skip_preflight=True)
    s = storage.load_scene(pid)
    assert s.provenance == "worldbuilder" and len(s.objects) == 43 and not s.shell
    assert s.room.width == 6.0 and s.room.source == "user-measured"
    assert any("lamp" in w for w in s.warnings) and any("calibrated" in w for w in s.warnings)
    assert "done" in stages


# ------------------------------------------------------------------ save / load

def scene_with(objects, **kw):
    return {"scene": {"name": "Room", "objects": objects, **kw}}


def obj(**kw):
    o = {"id": "a1", "name": "Chair", "kind": "chair", "group": "furniture", "position": [1, 0, 0], "rotation": 45,
         "dimensions": [0.75, 0.92, 0.78], "color": "#c2aa89", "asset": None, "mesh_name": None, "visible": True,
         "evidence": "Procedural asset; manually placed"}
    o.update(kw)
    return o


def test_save_and_reload(client):
    pid = client.post("/api/projects", json={"name": "Blank"}, headers=ORIGIN).json()["id"]
    body = scene_with([obj(), obj(id="b2", name="Desk", kind="desk", rotation=200)],
                      camera={"mode": "perspective", "position": [3, 2, 3], "target": [0, 0.5, 0]},
                      settings={"view": {"walls": False}})
    assert client.put(f"/api/projects/{pid}", json=body, headers=ORIGIN).status_code == 200
    s = client.get(f"/api/projects/{pid}").json()["scene"]
    assert [o["id"] for o in s["objects"]] == ["a1", "b2"]
    assert s["objects"][1]["rotation"] == -160  # normalized to [-180, 180)
    assert s["camera"]["position"] == [3, 2, 3] and s["settings"]["view"]["walls"] is False
    assert any(p["id"] == pid for p in client.get("/api/projects").json()["projects"])


@pytest.mark.parametrize("bad", [
    {"objects": [obj(), obj()]},                                   # duplicate ids
    {"objects": [obj(position=[1, 0, float("nan")])]},            # non-finite
    {"objects": [obj(dimensions=[0, 1, 1])]},                     # zero size
    {"objects": [obj(asset="../scene.json")]},                    # unsafe reference
    {"objects": [obj(asset="missing.glb", mesh_name="x")]},       # missing asset
    {"floor_texture": "nope.png"},
    {"room": {"width": 0.5, "depth": 4, "height": 2.7}},
    {"camera": {"x": float("inf")}},
    {"objects": [obj(color="red")]},
])
def test_invalid_scene_rejected(client, bad):
    pid = client.post("/api/projects", json={"name": "Blank"}, headers=ORIGIN).json()["id"]
    body = json.dumps(scene_with(**{"objects": [obj()], **bad})) if "objects" not in bad else json.dumps(scene_with(**bad))
    r = client.put(f"/api/projects/{pid}", content=body, headers={**ORIGIN, "Content-Type": "application/json"})
    assert r.status_code in (400, 422), r.text
    assert client.get(f"/api/projects/{pid}").json()["scene"]["objects"] == []  # unchanged


def test_asset_paths_are_contained(client):
    pid = client.post("/api/projects", json={"name": "x"}, headers=ORIGIN).json()["id"]
    for name in ("..%2F..%2Fetc%2Fpasswd", "project.json", "job.json", ".hidden", "scene.json%00"):
        assert client.get(f"/api/projects/{pid}/assets/{name}").status_code == 404
    assert client.get("/api/projects/not-a-project").status_code == 404


def test_cross_origin_mutations_rejected(client):
    r = client.post("/api/projects", json={"name": "x"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/projects", json={"name": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    r = client.get("/api/health", headers={"Host": "evil.example"})
    assert r.status_code == 403
    assert client.post("/api/projects", json={"name": "x"}, headers=ORIGIN).status_code == 200


# ------------------------------------------------------------------ GLB import

@needs_fixture
def test_import_worldbuilder_glb(client):
    scale = json.loads((FIX / "layout.json").read_text())["estimated_metric_scale"]
    data = (FIX / "scene_lite.glb").read_bytes()
    r = client.post(f"/api/import/glb?scale={scale}&name=Demo", content=data, headers=ORIGIN)
    assert r.status_code == 200, r.text
    p = r.json()
    s = p["scene"]
    assert s["provenance"] == "imported-glb" and s["shell"] is False
    assert len(s["objects"]) == 43
    names = {o["mesh_name"] for o in s["objects"]}
    assert {"041_sofa", "room_floor", "room_ceiling"} <= names
    structure = {o["mesh_name"] for o in s["objects"] if o["group"] == "structure"}
    assert structure == {"room_floor", "room_ceiling", "room_wall_x_min", "room_wall_x_max", "room_wall_z_min", "room_wall_z_max"}
    assert 5.5 < s["room"]["width"] < 6.5 and 2.3 < s["room"]["height"] < 3.0
    assert min(o["position"][1] for o in s["objects"]) >= -1e-6
    asset = s["objects"][0]["asset"]
    blob = client.get(f"/api/projects/{p['id']}/assets/{asset}").content
    reopened = trimesh.load(io.BytesIO(blob), file_type="glb", force="scene")
    assert len(reopened.graph.nodes_geometry) == 43
    assert len(glb.parse_glb(blob).get("images", [])) == 43  # textures embedded
    # bottom-centre pivots: each mesh sits on y=0 locally and is centred in x/z
    for node in list(reopened.graph.nodes_geometry)[:10]:
        T, g = reopened.graph[node]
        b = reopened.geometry[g].bounds
        assert abs(b[0][1]) < 1e-4 and abs(b[0][0] + b[1][0]) < 1e-3


def test_import_scale_and_centering():
    res = glb.import_glb(make_glb(box_scene(2, 1.0)), scale=0.5)
    assert len(res.meshes) == 2
    xs = sorted(m.position[0] for m in res.meshes)
    assert xs == pytest.approx([-0.5, 0.5])  # recentered, relative spacing kept (2 units * 0.5)
    assert all(m.position[1] == pytest.approx(0) for m in res.meshes)
    assert res.meshes[0].dimensions == pytest.approx([0.5, 0.5, 0.5])


@pytest.mark.parametrize("case,code", [
    ("magic", "invalid_glb"), ("version", "invalid_glb"), ("length", "invalid_glb"),
    ("ext_buffer", "external_uri"), ("ext_image", "external_uri"), ("draco", "unsupported_extension"),
    ("no_meshes", "no_meshes"), ("nan", "non_finite"), ("too_many_nodes", "too_complex"),
    ("scale_zero", "invalid_scale"), ("scale_huge", "invalid_scale"), ("tiny_scene", "invalid_scale"),
])
def test_invalid_glb_rejected(client, case, code):
    good = make_glb(box_scene(1))
    scale = 1.0
    if case == "magic":
        data = b"XXXX" + good[4:]
    elif case == "version":
        data = good[:4] + struct.pack("<I", 1) + good[8:]
    elif case == "length":
        data = good + b"\0\0\0\0"
    elif case == "ext_buffer":
        data = raw_glb({"asset": {"version": "2.0"}, "buffers": [{"uri": "scene.bin", "byteLength": 10}]})
    elif case == "ext_image":
        data = raw_glb({"asset": {"version": "2.0"}, "images": [{"uri": "textures/wood.png"}]})
    elif case == "draco":
        data = raw_glb({"asset": {"version": "2.0"}, "extensionsRequired": ["KHR_draco_mesh_compression"]})
    elif case == "no_meshes":
        data = raw_glb({"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "nodes": [{"name": "empty"}]})
    elif case == "nan":
        data = triangle_glb(np.array([[0, 0, 0], [1, 0, 0], [np.nan, 1, 0]]))
    elif case == "too_many_nodes":
        data = raw_glb({"asset": {"version": "2.0"}, "nodes": [{"mesh": 0}] * 1501, "meshes": [{"primitives": []}]})
    elif case == "scale_zero":
        data, scale = good, 0
    elif case == "scale_huge":
        data, scale = good, 1e9
    else:
        data, scale = good, 0.001  # 1 mm box
    r = client.post(f"/api/import/glb?scale={scale}", content=data, headers=ORIGIN)
    assert r.status_code in (400, 413), r.text
    assert r.json()["error"]["code"] == code, r.json()


# ------------------------------------------------------------------ export

def test_export_validates_and_returns(client):
    pid = client.post("/api/projects", json={"name": "Export me"}, headers=ORIGIN).json()["id"]
    data = make_glb(box_scene(2))
    r = client.post(f"/api/projects/{pid}/export", content=data, headers=ORIGIN)
    assert r.status_code == 200 and r.content == data
    assert 'filename="Export_me.glb"' in r.headers["content-disposition"]
    assert r.headers["x-stageai-meshes"] == "2"
    bad = client.post(f"/api/projects/{pid}/export", content=b"glTF" + b"\0" * 30, headers=ORIGIN)
    assert bad.status_code == 400
    nan = client.post(f"/api/projects/{pid}/export", content=triangle_glb(np.array([[0, 0, 0], [1, 0, 0], [np.inf, 1, 0]])), headers=ORIGIN)
    assert nan.status_code == 400


# ------------------------------------------------------------------ bundles

@needs_fixture
def test_bundle_round_trip_with_photo_texture_and_meshes(client):
    # guided project with original photo + texture + a procedural object
    photo = (FIX / "living-room-photo.jpg").read_bytes()
    pid = upload(client, photo, "living.jpg").json()["id"]
    client.post(f"/api/projects/{pid}/reconstruct", json={"mode": "guided", "corners": CORNERS}, headers=ORIGIN)
    assert wait_job(client, pid)["status"] == "done"
    s = client.get(f"/api/projects/{pid}").json()["scene"]
    s["objects"] = [obj()]
    client.put(f"/api/projects/{pid}", json={"scene": s}, headers=ORIGIN)
    bundle = client.get(f"/api/projects/{pid}/bundle").content
    names = zipfile.ZipFile(io.BytesIO(bundle)).namelist()
    assert "scene.json" in names and "original.jpg" in names and s["floor_texture"] in names
    assert not any(n.startswith(("job.json", "pipeline.log", "worldbuilder")) for n in names)
    p2 = client.post("/api/import/project", content=bundle, headers=ORIGIN).json()
    assert p2["id"] != pid and p2["scene"] == client.get(f"/api/projects/{pid}").json()["scene"]
    assert p2["has_original"]
    assert client.get(f"/api/projects/{p2['id']}/assets/original.jpg").content == photo
    # imported mesh project round trip
    scale = json.loads((FIX / "layout.json").read_text())["estimated_metric_scale"]
    p3 = client.post(f"/api/import/glb?scale={scale}", content=(FIX / "scene_lite.glb").read_bytes(), headers=ORIGIN).json()
    b3 = client.get(f"/api/projects/{p3['id']}/bundle").content
    p4 = client.post("/api/import/project", content=b3, headers=ORIGIN).json()
    asset = p4["scene"]["objects"][0]["asset"]
    assert client.get(f"/api/projects/{p4['id']}/assets/{asset}").content == \
        client.get(f"/api/projects/{p3['id']}/assets/{asset}").content


def _zip(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in entries:
            z.writestr(n, d)
    return buf.getvalue()


@pytest.mark.parametrize("case,code", [
    ("not_zip", "bad_bundle"), ("traversal", "unsafe_path"), ("absolute", "unsafe_path"),
    ("duplicate", "bad_bundle"), ("missing_asset", "missing_asset"), ("no_scene", "bad_bundle"),
    ("bad_scene", "invalid_scene"), ("external_ref", "invalid_scene"), ("too_big", "too_large"),
])
def test_invalid_bundles_rejected(client, case, code, monkeypatch):
    scene = json.dumps(Scene(name="x").model_dump()).encode()
    if case == "not_zip":
        data = b"hello"
    elif case == "traversal":
        data = _zip([("scene.json", scene), ("../evil.png", b"x")])
    elif case == "absolute":
        data = _zip([("scene.json", scene), ("/etc/evil.png", b"x")])
    elif case == "duplicate":
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data = _zip([("scene.json", scene), ("a.png", b"1"), ("a.png", b"2")])
    elif case == "missing_asset":
        s = Scene(name="x", floor_texture="floor.png").model_dump()
        data = _zip([("scene.json", json.dumps(s).encode())])
    elif case == "no_scene":
        data = _zip([("a.png", b"1")])
    elif case == "bad_scene":
        data = _zip([("scene.json", b'{"version": 1, "objects": [{"id": "x"}]}')])
    elif case == "external_ref":
        s = Scene(name="x").model_dump(); s["floor_texture"] = "https://evil.example/x.png"
        data = _zip([("scene.json", json.dumps(s).encode())])
    else:
        monkeypatch.setattr(storage, "BUNDLE_MAX_EXPANDED", 1000)
        data = _zip([("scene.json", scene), ("big.png", b"0" * 5000)])
    before = set(os.listdir(storage.data_dir()))
    r = client.post("/api/import/project", content=data, headers=ORIGIN)
    assert r.status_code in (400, 413), r.text
    assert r.json()["error"]["code"] == code
    assert set(os.listdir(storage.data_dir())) == before


# ------------------------------------------------------------------ upstream

def test_upstream_checkout_preserved():
    up = ROOT / "upstream" / "WorldBuilder"
    if not up.exists():
        pytest.skip("upstream not checked out")
    assert (up / "LICENSE").read_text().startswith("MIT License")
    assert "GNU GENERAL PUBLIC LICENSE" in (up / "integrations" / "blender_worldbuilder" / "LICENSE").read_text()
    assert "def process_image(" in (up / "main.py").read_text()
    assert pipeline.capabilities(refresh=True)["worldbuilder"]["matches_pin"] is True
