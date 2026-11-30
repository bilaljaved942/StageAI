"""AI room from one photo of an EMPTY room -> textured 3D room shell.

Models (run locally, downloaded once from Hugging Face):
  * MoGe-2 (Microsoft, ``Ruicheng/moge-2-vitl-normal``): a metric 3D point for every pixel,
    surface normals and the camera intrinsics, from a single image.
  * UperNet + ConvNeXt trained on ADE20K (``openmmlab/upernet-convnext-base``, MIT licence): labels
    every pixel as wall / floor / ceiling / window / door / other.

Geometry (plain maths, no AI):
  1. Fit the floor plane (RANSAC) -> "up" direction and camera height.
  2. Find the dominant wall direction from wall normals (rooms are assumed rectangular,
     i.e. walls meet at right angles) and place each visible wall where its points lie.
  3. Ceiling height = median height of ceiling points (or the user's measured height).
  4. Walls the photo can't see (usually the one behind the camera) are placed just behind
     the camera and flagged as estimated.
Textures: every texel of the floor, ceiling and four walls is projected back into the photo and
sampled, so windows, doors, paint and floor boards come straight from the image. Parts the
camera never saw are filled by mirroring the nearest seen area (floor / walls) or with the
wall's median colour, and reported as estimated.
"""

from __future__ import annotations

import math
import os
import threading
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from PIL import Image

MOGE_MODEL = os.environ.get("STAGEAI_MOGE_MODEL", "Ruicheng/moge-2-vitl-normal")
SEG_MODEL = os.environ.get("STAGEAI_SEG_MODEL", "openmmlab/upernet-convnext-base")
INFER_SIDE = 1024          # long side the models see
DEFAULT_HEIGHT = 2.6       # m, when no ceiling is visible and nothing was measured
TEX_PX_PER_M = 256         # texture resolution
TEX_MAX = 2048

# ADE20K class names -> our surface groups
FLOOR_NAMES = {"floor", "rug"}
CEIL_NAMES = {"ceiling"}
WALL_NAMES = {"wall"}
WINDOW_NAMES = {"windowpane", "window", "curtain", "blind", "screen door, screen"}
DOOR_NAMES = {"door", "double door"}
FLOOR, CEIL, WALL, WINDOW, DOOR, OTHER = 1, 2, 3, 4, 5, 0

SURFACES = ("floor", "ceiling", "back", "front", "left", "right")


class Photo3DError(Exception):
    def __init__(self, code: str, message: str, fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.fix = code, message, fix


def available() -> tuple[bool, str]:
    """Are the optional AI packages installed?"""
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
        from moge.model.v2 import MoGeModel  # noqa: F401
        import cv2  # noqa: F401
    except Exception as e:  # pragma: no cover - depends on the environment
        return False, f"{type(e).__name__}: {e}"
    return True, ""


# ------------------------------------------------------------------ models
_lock = threading.Lock()
_models: dict = {}


def _device():
    import torch
    if torch.backends.mps.is_available():
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


def _load():
    with _lock:
        if not _models:
            import torch
            from moge.model.v2 import MoGeModel
            from transformers import AutoImageProcessor, UperNetForSemanticSegmentation
            dev = _device()
            _models["device"] = dev
            _models["moge"] = MoGeModel.from_pretrained(MOGE_MODEL).to(dev).eval()
            _models["seg_proc"] = AutoImageProcessor.from_pretrained(SEG_MODEL)
            _models["seg"] = UperNetForSemanticSegmentation.from_pretrained(SEG_MODEL).to(dev).eval()
            torch.set_grad_enabled(False)
    return _models


def run_models(im: Image.Image) -> dict:
    """MoGe point map + UperNet labels at the same (downscaled) resolution."""
    import torch
    m = _load()
    small = im.copy()
    small.thumbnail((INFER_SIDE, INFER_SIDE), Image.LANCZOS)
    x = torch.tensor(np.asarray(small, dtype=np.float32) / 255.0, device=m["device"]).permute(2, 0, 1)
    with torch.no_grad():
        out = m["moge"].infer(x, use_fp16=False)
        # 576 = 18 x 32: the UperNet pooling grid (1, 2, 3, 6) divides it exactly (needed on Apple MPS)
        inp = m["seg_proc"](images=small.resize((576, 576), Image.BICUBIC), return_tensors="pt",
                            do_resize=False).to(m["device"])
        logits = m["seg"](**inp).logits
        logits = torch.nn.functional.interpolate(logits, size=(small.height, small.width), mode="bilinear", align_corners=False)
        ade = logits.argmax(1)[0].cpu().numpy()
    names = m["seg"].config.id2label
    groups = np.zeros(ade.shape, np.uint8)
    for idx, name in names.items():
        key = name.strip().lower()
        g = (FLOOR if key in FLOOR_NAMES else CEIL if key in CEIL_NAMES else WALL if key in WALL_NAMES
             else WINDOW if key in WINDOW_NAMES else DOOR if key in DOOR_NAMES else OTHER)
        if g:
            groups[ade == int(idx)] = g
    res = {k: v.float().cpu().numpy() for k, v in out.items()}
    res["labels"] = groups
    res["size"] = small.size
    return res


# ------------------------------------------------------------------ geometry
def _fit_plane(pts: np.ndarray, thresh: float, iters: int = 400, seed: int = 0):
    """RANSAC plane n.p + d = 0, refined by SVD on the inliers."""
    rng = np.random.default_rng(seed)
    best, best_n = None, -1
    for _ in range(iters):
        a, b, c = pts[rng.choice(len(pts), 3, replace=False)]
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n)
        if ln < 1e-9:
            continue
        n /= ln
        d = -n @ a
        inl = np.abs(pts @ n + d) < thresh
        k = int(inl.sum())
        if k > best_n:
            best, best_n = inl, k
    if best is None:
        raise Photo3DError("no_floor", "Couldn't find a flat floor in the photo.")
    p = pts[best]
    cen = p.mean(0)
    n = np.linalg.svd(p - cen)[2][-1]
    return n, -n @ cen, best


@dataclass
class RoomFit:
    width: float
    depth: float
    height: float
    textures: dict = field(default_factory=dict)      # surface -> PIL image
    coverage: dict = field(default_factory=dict)      # surface -> share seen in the photo
    estimated: list = field(default_factory=list)     # surfaces placed by guess
    camera: dict = field(default_factory=dict)        # photo viewpoint in room coordinates
    wall_color: str = "#eeeeee"
    height_source: str = "photo"                       # photo | measured | default
    openings: list = field(default_factory=list)      # windows/doors: {kind, wall, x0, x1, y0, y1}
    warnings: list = field(default_factory=list)


def fit_room(out: dict, measured_height: Optional[float] = None) -> tuple[RoomFit, dict]:
    P = out["points"]                      # (H, W, 3) camera coords: x right, y down, z forward
    valid = out["mask"] > 0.5
    valid &= np.isfinite(P).all(-1)
    lab = out["labels"]
    N = out.get("normal")
    if N is None or not np.isfinite(N).any():
        N = _normals_from_points(P)

    floor_m = valid & (lab == FLOOR)
    if floor_m.sum() < 400:
        raise Photo3DError("no_floor", "Couldn't see enough floor in the photo.",
                           "Use a photo that shows the floor, taken from standing height.")
    fp = P[floor_m]
    sub = fp[np.random.default_rng(1).choice(len(fp), min(len(fp), 20000), replace=False)]
    scale = float(np.median(np.linalg.norm(sub, axis=1)))
    up, d, _ = _fit_plane(sub, thresh=max(0.015, 0.008 * scale))
    if d < 0:                                   # orient so the camera is above the floor
        up, d = -up, -d
    cam_h = d                                    # camera height above the floor (metres)

    # --- dominant wall direction (Manhattan) from wall/window/door normals
    wallish = valid & np.isin(lab, (WALL, WINDOW, DOOR))
    if wallish.sum() < 400:
        raise Photo3DError("no_walls", "Couldn't see enough wall in the photo.",
                           "Use a photo that shows at least one full wall.")
    wn = N[wallish].astype(np.float64)
    wp = P[wallish].astype(np.float64)
    wn /= np.linalg.norm(wn, axis=1, keepdims=True) + 1e-9
    wn[(wn * -wp).sum(1) < 0] *= -1             # normals point toward the camera (into the room)
    wh = wn - np.outer(wn @ up, up)
    keep = np.linalg.norm(wh, axis=1) > 0.85     # nearly vertical surfaces only
    wh, wp = wh[keep], wp[keep]
    if len(wh) < 300:
        raise Photo3DError("no_walls", "Couldn't measure the walls in this photo.")
    wh /= np.linalg.norm(wh, axis=1, keepdims=True)
    e1 = np.array([1.0, 0, 0]) - up * up[0]
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(up, e1)
    theta = np.arctan2(wh @ e2, wh @ e1)
    phi = np.angle(np.exp(4j * theta).mean()) / 4
    A = math.cos(phi) * e1 + math.sin(phi) * e2
    B = np.cross(up, A)

    # --- place each visible wall: bound[axis_dir] = plane offset along that axis
    dirs = {"+A": A, "-A": -A, "+B": B, "-B": -B}
    bounds, counts = {}, {}
    for key, v in dirs.items():
        sel = (wh @ v) > math.cos(math.radians(25))
        counts[key] = int(sel.sum())
        if sel.sum() >= max(250, 0.03 * len(wh)):
            c = wp[sel] @ v
            med = np.median(c)
            c = c[np.abs(c - med) < 0.15]
            bounds[key] = float(np.median(c))   # points with inward normal v satisfy p.v = bound
    # interior along A: [lowA, highA]; wall with inward normal +A sits at p.A = lowA
    fpts = fp[np.random.default_rng(2).choice(len(fp), min(len(fp), 20000), replace=False)]

    def extent(axis: np.ndarray, low_key: str, high_key: str):
        proj = fpts @ axis
        est = []
        lo = bounds.get(low_key)
        hi = -bounds[high_key] if high_key in bounds else None
        if lo is None:
            lo = min(float(np.percentile(proj, 1)), -0.3) - 0.3
            est.append(low_key)
        if hi is None:
            hi = max(float(np.percentile(proj, 99)), 0.3) + 0.3
            est.append(high_key)
        return lo, hi, est

    loA, hiA, estA = extent(A, "+A", "-A")
    loB, hiB, estB = extent(B, "+B", "-B")

    # --- ceiling
    ceil_m = valid & (lab == CEIL)
    height_source = "default"
    H = DEFAULT_HEIGHT
    if ceil_m.sum() >= 300:
        hts = P[ceil_m] @ up + d
        hts = hts[(hts > 1.5) & (hts < 8)]
        if len(hts) >= 200:
            H = float(np.median(hts))
            height_source = "photo"
    # A measured height rescales the whole room only when the ceiling was seen (otherwise MoGe's
    # metric scale is the better guess for width/depth and the height is just set).
    s = measured_height / H if (measured_height and height_source == "photo") else 1.0
    if measured_height:
        H = measured_height
        height_source = "measured"
    loA, hiA, loB, hiB, cam_h = loA * s, hiA * s, loB * s, hiB * s, cam_h * s

    # --- room frame: camera looks toward the back wall (-Z in the editor)
    fwd = np.array([0.0, 0, 1])
    fh = fwd - up * (fwd @ up)
    if abs(fh @ A) >= abs(fh @ B):
        depth_axis, lo_d, hi_d, est_d, keys_d = A, loA, hiA, estA, ("+A", "-A")
        width_axis, lo_w, hi_w, est_w, keys_w = B, loB, hiB, estB, ("+B", "-B")
    else:
        depth_axis, lo_d, hi_d, est_d, keys_d = B, loB, hiB, estB, ("+B", "-B")
        width_axis, lo_w, hi_w, est_w, keys_w = A, loA, hiA, estA, ("+A", "-A")
    sign = -1.0 if fh @ depth_axis > 0 else 1.0       # Z points from the back wall toward the camera
    Z = sign * depth_axis
    X = np.cross(up, Z)
    sx = 1.0 if X @ width_axis > 0 else -1.0
    # bounds in room X / Z
    z_lo, z_hi = sorted((sign * lo_d, sign * hi_d))
    x_lo, x_hi = sorted((sx * lo_w, sx * hi_w))
    W, D = x_hi - x_lo, z_hi - z_lo
    cx, cz = (x_lo + x_hi) / 2, (z_lo + z_hi) / 2

    # which named walls are estimated
    def wall_name(key: str) -> str:
        v = dirs[key]
        # inward normal v; the wall sits on the opposite side
        if abs(v @ Z) > 0.9:
            return "back" if v @ Z > 0 else "front"
        return "left" if v @ X > 0 else "right"
    estimated = sorted({wall_name(k) for k in est_d + est_w})

    W, D = float(np.clip(W, 1.0, 50.0)), float(np.clip(D, 1.0, 50.0))
    H = float(np.clip(H, 1.8, 10.0))

    # camera pose in room coordinates (floor at y=0, room centred on x/z)
    cam_pos = np.array([-cx, cam_h, -cz])
    fwd_w = np.array([fwd @ X, fwd @ up, fwd @ Z])
    up_cam = np.array([0.0, -1, 0])
    up_w = np.array([up_cam @ X, up_cam @ up, up_cam @ Z])
    K = out["intrinsics"]
    fov = math.degrees(2 * math.atan(0.5 / float(K[1, 1])))

    fit = RoomFit(width=W, depth=D, height=H, estimated=estimated, height_source=height_source,
                  camera={"position": cam_pos.round(4).tolist(),
                          "target": (cam_pos + 2.5 * fwd_w).round(4).tolist(),
                          "up": up_w.round(4).tolist(), "fov": round(fov, 2)})
    frame = {"X": X, "up": up, "Z": Z, "cx": cx, "cz": cz, "d": d, "s": s, "K": K}
    return fit, frame


def _normals_from_points(P: np.ndarray) -> np.ndarray:
    dx = np.gradient(P, axis=1)
    dy = np.gradient(P, axis=0)
    n = np.cross(dx, dy)
    return n / (np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9)


# ------------------------------------------------------------------ textures
def _surface_grid(name: str, W: float, D: float, H: float):
    """World points (room coords) for every texel, matching three.js BoxGeometry / PlaneGeometry UVs
    of the face that looks into the room. Returns (points[h, w, 3], (h, w))."""
    def res(a, b):
        k = min(TEX_PX_PER_M, TEX_MAX / max(a, b))
        return max(8, int(round(a * k))), max(8, int(round(b * k)))
    if name in ("back", "front"):
        nu, nv = res(W, H)
    elif name in ("left", "right"):
        nu, nv = res(D, H)
    else:
        nu, nv = res(W, D)
    u = (np.arange(nu) + 0.5) / nu
    v = (np.arange(nv) + 0.5) / nv
    uu, vv = np.meshgrid(u, v)                  # vv: 0 = top row
    pts = np.zeros((nv, nu, 3))
    if name == "back":     # +z face of the wall at z=-D/2: u -> +x, top row = ceiling
        pts[..., 0] = -W / 2 + uu * W; pts[..., 1] = H - vv * H; pts[..., 2] = -D / 2
    elif name == "front":  # -z face at z=+D/2: u -> -x
        pts[..., 0] = W / 2 - uu * W; pts[..., 1] = H - vv * H; pts[..., 2] = D / 2
    elif name == "left":   # +x face at x=-W/2: u -> -z
        pts[..., 0] = -W / 2; pts[..., 1] = H - vv * H; pts[..., 2] = D / 2 - uu * D
    elif name == "right":  # -x face at x=+W/2: u -> +z
        pts[..., 0] = W / 2; pts[..., 1] = H - vv * H; pts[..., 2] = -D / 2 + uu * D
    elif name == "floor":  # PlaneGeometry rotated -90deg about x: top row = back (z=-D/2)
        pts[..., 0] = -W / 2 + uu * W; pts[..., 1] = 0; pts[..., 2] = -D / 2 + vv * D
    elif name == "ceiling":  # -y face of the ceiling box: top row = front (z=+D/2)
        pts[..., 0] = -W / 2 + uu * W; pts[..., 1] = H; pts[..., 2] = D / 2 - vv * D
    return pts


ALLOWED = {  # photo labels a texel may take its colour from
    "floor": (FLOOR, OTHER),
    "ceiling": (CEIL, OTHER),
    "back": (WALL, WINDOW, DOOR, OTHER), "front": (WALL, WINDOW, DOOR, OTHER),
    "left": (WALL, WINDOW, DOOR, OTHER), "right": (WALL, WINDOW, DOOR, OTHER),
}


def project_textures(photo: Image.Image, out: dict, fit: RoomFit, frame: dict) -> None:
    import cv2
    img = np.asarray(photo.convert("RGB"))
    ih, iw = img.shape[:2]
    lab = out["labels"]
    lh, lw = lab.shape
    X, up, Z, cx, cz, d, s, K = (frame[k] for k in ("X", "up", "Z", "cx", "cz", "d", "s", "K"))
    wall_cols = []
    raw = {}
    for name in SURFACES:
        w = _surface_grid(name, fit.width, fit.depth, fit.height)
        # room coords -> camera coords (undo the height scale s)
        rx, ry, rz = (w[..., 0] + cx * s) / s, w[..., 1] / s, (w[..., 2] + cz * s) / s
        p = (rx[..., None] * X + (ry - d)[..., None] * up + rz[..., None] * Z)
        z = p[..., 2]
        ok = z > 0.05
        un = np.where(ok, K[0, 0] * p[..., 0] / np.where(ok, z, 1) + K[0, 2], -1)
        vn = np.where(ok, K[1, 1] * p[..., 1] / np.where(ok, z, 1) + K[1, 2], -1)
        ok &= (un >= 0) & (un < 1) & (vn >= 0) & (vn < 1)
        li = np.clip((vn * lh).astype(int), 0, lh - 1)
        lj = np.clip((un * lw).astype(int), 0, lw - 1)
        ok &= np.isin(lab[li, lj], ALLOWED[name])
        mapx = (un * iw - 0.5).astype(np.float32)
        mapy = (vn * ih - 0.5).astype(np.float32)
        tex = cv2.remap(img, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        raw[name] = (tex, ok)
        if name in ("back", "front", "left", "right") and ok.any():
            seen = tex[ok & np.isin(lab[li, lj], (WALL,))]
            if len(seen):
                wall_cols.append(seen.reshape(-1, 3))
        # windows / doors on walls (for the editor and the GLB)
        if name in ("back", "front", "left", "right"):
            for kind, code in (("window", WINDOW), ("door", DOOR)):
                mask = ok & (lab[li, lj] == code)
                fit.openings.extend(_openings(mask, name, kind, fit))
    med = np.median(np.concatenate(wall_cols), axis=0) if wall_cols else np.array([236, 234, 229])
    fit.wall_color = "#%02x%02x%02x" % tuple(int(c) for c in med)
    for name, (tex, ok) in raw.items():
        fit.coverage[name] = round(float(ok.mean()), 3)
        fit.textures[name] = Image.fromarray(_fill(tex, ok, med, mirror=(name in ("floor", "back", "left", "right"))))
        if fit.coverage[name] < 0.02 and name not in fit.estimated:
            fit.estimated.append(name)


def _openings(mask: np.ndarray, wall: str, kind: str, fit: RoomFit) -> list:
    import cv2
    if mask.sum() < 50:
        return []
    m = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(m)
    h, w = mask.shape
    span = fit.width if wall in ("back", "front") else fit.depth
    res = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < 0.002 * h * w:
            continue
        res.append({"kind": kind, "wall": wall,
                    "u0": round(x / w * span, 3), "u1": round((x + bw) / w * span, 3),
                    "top": round(fit.height - y / h * fit.height, 3),
                    "bottom": round(fit.height - (y + bh) / h * fit.height, 3)})
    return res


def _fill(tex: np.ndarray, ok: np.ndarray, med: np.ndarray, mirror: bool) -> np.ndarray:
    """Fill texels the camera never saw: mirror the seen area outward, then smooth the seam."""
    import cv2
    out = tex.copy()
    if ok.all():
        return out
    if not ok.any():
        base = np.empty_like(out)
        base[:] = med.astype(np.uint8)
        noise = np.random.default_rng(3).normal(0, 2.0, out.shape[:2])[..., None]
        return np.clip(base + noise, 0, 255).astype(np.uint8)
    filled = None
    if mirror:
        # core = the block of rows/columns that are mostly seen; patch its small holes, then
        # mirror it outward so floor boards / wall texture continue naturally
        rows = np.where(ok.mean(1) > 0.5)[0]
        cols = np.where(ok.mean(0) > 0.5)[0]
        if len(rows) >= 8 and len(cols) >= 8:
            r0, r1, c0, c1 = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
            core = tex[r0:r1, c0:c1].copy()
            hole = ~ok[r0:r1, c0:c1]
            if hole.any():   # patch at 1/4 size (full-size inpainting is very slow), paste into holes only
                hs, ws = max(4, core.shape[0] // 4), max(4, core.shape[1] // 4)
                small = cv2.resize(core, (ws, hs), interpolation=cv2.INTER_AREA)
                sh = cv2.resize(hole.astype(np.uint8), (ws, hs), interpolation=cv2.INTER_NEAREST)
                small = cv2.inpaint(small, sh, 3, cv2.INPAINT_TELEA)
                up = cv2.resize(small, (core.shape[1], core.shape[0]), interpolation=cv2.INTER_LINEAR)
                core[hole] = up[hole]
            filled = np.pad(core, ((r0, tex.shape[0] - r1), (c0, tex.shape[1] - c1), (0, 0)), mode="symmetric")
    if filled is None:
        small = cv2.resize(tex, (max(8, tex.shape[1] // 4), max(8, tex.shape[0] // 4)), interpolation=cv2.INTER_AREA)
        sm = cv2.resize((~ok).astype(np.uint8), (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
        small = cv2.inpaint(small, sm, 5, cv2.INPAINT_TELEA)
        filled = cv2.resize(small, (tex.shape[1], tex.shape[0]), interpolation=cv2.INTER_LINEAR)
    # feather the seam between real and filled texels
    k = np.clip(cv2.GaussianBlur(ok.astype(np.float32), (0, 0), 3), 0, 1)
    k = np.where(ok, np.maximum(k, 0.85), k * 0.85)[..., None]
    return (tex * k + filled * (1 - k)).astype(np.uint8)


# ------------------------------------------------------------------ entry point
def reconstruct(photo: Image.Image, measured_height: Optional[float] = None) -> RoomFit:
    out = run_models(photo)
    fit, frame = fit_room(out, measured_height)
    project_textures(photo, out, fit, frame)
    if fit.estimated:
        fit.warnings.append("Not visible in the photo, so estimated: " + ", ".join(fit.estimated) + ".")
    if fit.height_source == "default":
        fit.warnings.append(f"Ceiling not visible: height set to {DEFAULT_HEIGHT} m. Enter the real height if you know it.")
    elif fit.height_source == "photo":
        fit.warnings.append("Size estimated by AI. Enter the real ceiling height for exact measurements.")
    lab = out["labels"]
    if (lab == OTHER).mean() > 0.25:
        fit.warnings.append("The photo seems to contain furniture; it will be painted onto the walls/floor.")
    return fit
