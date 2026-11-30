"""Room fitting for the AI room flow, checked on a synthetic point map with known answers.

The models (MoGe-2, UperNet) are not needed: we build the per-pixel 3D points, normals and labels
they would return for a perfect empty 4.0 x 6.0 x 2.6 m room, then check the fitted room."""

import math

import numpy as np
import pytest

from stageai import photo3d as p3d


def synthetic_room(W=4.0, D=6.0, H=2.6, cam_h=1.4, cam_z=2.0, yaw_deg=10.0, h=120, w=160, f=0.62):
    """Camera inside the room (OpenCV axes: x right, y down, z forward), looking at the back wall,
    turned by yaw. Returns the dict photo3d.run_models would produce."""
    K = np.array([[f, 0, 0.5], [0, f * w / h, 0.5], [0, 0, 1.0]])
    u, v = np.meshgrid((np.arange(w) + 0.5) / w, (np.arange(h) + 0.5) / h)
    rays = np.stack([(u - 0.5) / K[0, 0], (v - 0.5) / K[1, 1], np.ones_like(u)], -1)
    yaw = math.radians(yaw_deg)
    R = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
    # room in camera coords: floor at y=+cam_h, ceiling at y=cam_h-H, walls at x=+-W/2,
    # back wall at z = D/2 + (D/2 - cam_z) ... camera sits cam_z in front of the room centre
    cx = 0.3                                          # camera a little right of centre
    planes = [  # (normal, offset, label): points satisfy n.p = offset
        (np.array([0, 1.0, 0]), cam_h, p3d.FLOOR),
        (np.array([0, 1.0, 0]), cam_h - H, p3d.CEIL),
        (np.array([1.0, 0, 0]), -W / 2 - cx, p3d.WALL),
        (np.array([1.0, 0, 0]), W / 2 - cx, p3d.WALL),
        (np.array([0, 0, 1.0]), D / 2 + cam_z, p3d.WALL),   # back
        (np.array([0, 0, 1.0]), -(D / 2 - cam_z), p3d.WALL),  # front (behind the camera)
    ]
    dirs = rays @ R.T
    best_t = np.full((h, w), np.inf)
    pts = np.zeros((h, w, 3)); nrm = np.zeros((h, w, 3)); lab = np.zeros((h, w), np.uint8)
    for n, off, l in planes:
        denom = dirs @ n
        with np.errstate(divide="ignore", invalid="ignore"):
            t = off / denom
        t[(denom == 0) | (t <= 0)] = np.inf
        hit = t < best_t
        best_t[hit] = t[hit]
        pts[hit] = dirs[hit] * t[hit, None]
        nrm[hit] = -np.sign(denom[hit])[:, None] * n   # facing the camera
        lab[hit] = l
    # a window on the back wall
    back = (lab == p3d.WALL) & (np.abs(pts[..., 2] - (D / 2 + cam_z)) < 1e-6)
    win = back & (np.abs(pts[..., 0]) < 0.6) & (pts[..., 1] > cam_h - 2.1) & (pts[..., 1] < cam_h - 0.9)
    lab[win] = p3d.WINDOW
    return {"points": pts.astype(np.float32), "normal": nrm.astype(np.float32), "mask": np.ones((h, w), np.float32),
            "intrinsics": K, "labels": lab, "size": (w, h)}


def test_fit_recovers_room_size_and_camera():
    out = synthetic_room()
    fit, frame = p3d.fit_room(out)
    assert fit.width == pytest.approx(4.0, abs=0.05)
    assert fit.height == pytest.approx(2.6, abs=0.05)
    assert fit.height_source == "photo"
    # the wall behind the camera can't be seen: it is estimated, not measured
    assert fit.estimated == ["front"]
    # camera height above the floor and distance to the back wall
    assert fit.camera["position"][1] == pytest.approx(1.4, abs=0.05)
    back_z = -fit.depth / 2
    assert fit.camera["position"][2] - back_z == pytest.approx(3.0 + 2.0, abs=0.08)
    assert 40 < fit.camera["fov"] < 120


def test_measured_height_rescales_room():
    fit, _ = p3d.fit_room(synthetic_room(), measured_height=2.86)   # 10 % taller
    assert fit.height == pytest.approx(2.86, abs=1e-6)
    assert fit.width == pytest.approx(4.4, abs=0.06)
    assert fit.height_source == "measured"


def test_textures_cover_seen_surfaces_and_find_window():
    out = synthetic_room()
    fit, frame = p3d.fit_room(out)
    # a photo with a different colour per label so we can check what each surface sampled
    colours = {p3d.FLOOR: (150, 110, 70), p3d.CEIL: (250, 250, 250), p3d.WALL: (200, 200, 190), p3d.WINDOW: (90, 160, 230)}
    img = np.zeros(out["labels"].shape + (3,), np.uint8)
    for k, c in colours.items():
        img[out["labels"] == k] = c
    from PIL import Image
    p3d.project_textures(Image.fromarray(img), out, fit, frame)
    assert set(fit.textures) == set(p3d.SURFACES)
    assert fit.coverage["back"] > 0.8 and fit.coverage["front"] == 0
    floor = np.asarray(fit.textures["floor"]).reshape(-1, 3).mean(0)
    assert abs(floor[0] - 150) < 25 and abs(floor[2] - 70) < 25          # floor looks like floor
    assert any(o["kind"] == "window" and o["wall"] == "back" for o in fit.openings)
    win = next(o for o in fit.openings if o["kind"] == "window")
    assert win["bottom"] == pytest.approx(0.9, abs=0.15) and win["top"] == pytest.approx(2.1, abs=0.15)


def test_no_floor_is_a_clear_error():
    out = synthetic_room()
    out["labels"][out["labels"] == p3d.FLOOR] = p3d.WALL
    with pytest.raises(p3d.Photo3DError) as e:
        p3d.fit_room(out)
    assert e.value.code == "no_floor"
