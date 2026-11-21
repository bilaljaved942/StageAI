"""Web API: accounts, uploads, privacy between users, worker hand-off.

Uses a temporary SQLite database and storage folder; no models or GPU needed.
"""

import io
import os
import tempfile
from types import SimpleNamespace

_tmp = tempfile.mkdtemp()
os.environ["STAGEAI_DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["STAGEAI_STORAGE_DIR"] = f"{_tmp}/storage"
os.environ["STAGEAI_JWT_SECRET"] = "test-secret-test-secret-test-secret-1234"

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from stageai import worker  # noqa: E402
from stageai.api.db import Base, SessionLocal, engine  # noqa: E402
from stageai.api.main import app  # noqa: E402
from stageai.api.models import Job, Room  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


def client() -> TestClient:
    return TestClient(app)


def signup(c: TestClient, email="ana@example.com", password="correct-horse"):
    r = c.post("/api/auth/signup", json={"email": email, "password": password, "name": "Ana"})
    assert r.status_code == 201, r.text
    return r.json()


def jpeg_bytes(w=320, h=240) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 190, 180)).save(buf, "JPEG")
    return buf.getvalue()


def upload(c: TestClient) -> dict:
    r = c.post("/api/rooms", files={"file": ("living.jpg", jpeg_bytes(), "image/jpeg")})
    assert r.status_code == 201, r.text
    return r.json()


def test_signup_login_logout():
    c = client()
    user = signup(c)
    assert c.get("/api/auth/me").json()["email"] == user["email"]

    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401

    assert c.post("/api/auth/login", json={"email": "ana@example.com", "password": "wrong-pass"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "ANA@example.com", "password": "correct-horse"}).status_code == 200
    assert c.get("/api/auth/me").status_code == 200


def test_signup_rules():
    c = client()
    signup(c)
    assert client().post("/api/auth/signup", json={"email": "ana@example.com", "password": "another-pass"}).status_code == 409
    assert client().post("/api/auth/signup", json={"email": "bob@example.com", "password": "short"}).status_code == 422
    assert client().post("/api/auth/signup", json={"email": "not-an-email", "password": "long-enough"}).status_code == 422


def test_login_required():
    c = client()
    assert c.get("/api/rooms").status_code == 401
    assert c.post("/api/rooms", files={"file": ("a.jpg", jpeg_bytes(), "image/jpeg")}).status_code == 401


def test_upload_and_history():
    c = client()
    signup(c)
    room = upload(c)
    assert room["status"] == "queued" and room["title"] == "living"
    rooms = c.get("/api/rooms").json()
    assert [r["id"] for r in rooms] == [room["id"]]
    assert c.get(room["image"]).status_code == 200            # owner can see the photo


def test_rejects_non_images():
    c = client()
    signup(c)
    r = c.post("/api/rooms", files={"file": ("x.jpg", b"not really a jpeg", "image/jpeg")})
    assert r.status_code == 415
    r = c.post("/api/rooms", files={"file": ("x.gif", b"GIF89a", "image/gif")})
    assert r.status_code == 415


def test_users_cannot_see_each_others_rooms():
    a, b = client(), client()
    signup(a, "ana@example.com")
    signup(b, "bob@example.com")
    room = upload(a)

    assert b.get("/api/rooms").json() == []
    assert b.get(f"/api/rooms/{room['id']}").status_code == 404
    assert b.get(room["image"]).status_code == 404            # can't fetch the file either
    assert b.delete(f"/api/rooms/{room['id']}").status_code == 404
    assert b.post(f"/api/rooms/{room['id']}/stage",
                  json={"room_type": "bedroom", "style": "modern"}).status_code == 404


def test_file_paths_cannot_escape_storage():
    c = client()
    user = signup(c)
    assert c.get(f"/api/files/users/{user['id']}/../../test.db").status_code == 404


def _fake_analysis(paint_share: float):
    h, w = 64, 96
    paint = np.zeros((h, w), bool)
    paint[: int(h * paint_share) or 0] = True
    return SimpleNamespace(
        image=Image.new("RGB", (w, h), (180, 170, 160)), paint_mask=paint,
        groups={"floor": paint}, room={"suggestion": "bedroom", "needs_user_confirmation": True})


def test_worker_analysis_then_staging_queue(monkeypatch):
    c = client()
    signup(c)
    room = upload(c)
    monkeypatch.setattr(worker, "_analysis_for", lambda r: _fake_analysis(0.4))

    # stage before analysis -> not ready
    body = {"room_type": "bedroom", "style": "modern", "engine": "preview"}
    assert c.post(f"/api/rooms/{room['id']}/stage", json=body).status_code == 409

    with SessionLocal() as db:
        assert worker.run_once(db)                              # analyses the room
    r = c.get(f"/api/rooms/{room['id']}").json()
    assert r["status"] == "ready" and r["suggestion"] == "bedroom" and r["width"] == 96
    assert c.get(r["image"]).status_code == 200                 # resized input saved

    job = c.post(f"/api/rooms/{room['id']}/stage", json=body)
    assert job.status_code == 201 and job.json()["status"] == "queued"
    assert c.post(f"/api/rooms/{room['id']}/stage", json=body).status_code == 409   # one at a time
    assert c.delete(f"/api/rooms/{room['id']}").status_code == 409                  # busy: can't delete


def test_worker_rejects_photo_without_floor(monkeypatch):
    c = client()
    signup(c)
    room = upload(c)
    monkeypatch.setattr(worker, "_analysis_for", lambda r: _fake_analysis(0.0))
    with SessionLocal() as db:
        worker.run_once(db)
    r = c.get(f"/api/rooms/{room['id']}").json()
    assert r["status"] == "failed" and "floor" in r["error"]


def test_recover_requeues_interrupted_work():
    c = client()
    user = signup(c)
    room = upload(c)
    with SessionLocal() as db:
        db.get(Room, room["id"]).status = "ready"
        db.add(Job(id="j1", room_id=room["id"], user_id=user["id"], room_type="bedroom",
                   style="modern", engine="preview", status="running", attempt=2))
        db.commit()
        worker.recover(db)
        j = db.get(Job, "j1")
        assert j.status == "queued" and j.attempt == 0


def test_delete_room_removes_files():
    c = client()
    signup(c)
    room = upload(c)
    assert c.delete(f"/api/rooms/{room['id']}").status_code == 200
    assert c.get("/api/rooms").json() == []
    assert c.get(room["image"]).status_code == 404
