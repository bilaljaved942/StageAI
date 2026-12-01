"""Download the ready-made furniture models listed in stageai/catalog/models.json.

All models come from Poly Haven (polyhaven.com) and are CC0 (public domain).
Files go to stageai/static/models/<id>/ (git-ignored). Already downloaded models
are skipped, so it is safe to run again.

    .venv/bin/python scripts/fetch_models.py            # all models, 1k textures
    .venv/bin/python scripts/fetch_models.py --res 2k   # sharper, about 4x larger
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    import requests
except ImportError:  # e.g. a bare build machine: fall back to the standard library
    requests = None
import urllib.error
import urllib.request


class _Resp:
    def __init__(self, status: int, content: bytes):
        self.status_code, self.content = status, content
        self.ok = 200 <= status < 300

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


class UrllibSession:
    """The tiny part of requests.Session this script uses."""
    def __init__(self):
        self.headers: dict[str, str] = {}

    def get(self, url: str, timeout: float = 60):
        r = urllib.request.Request(url, headers=self.headers)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as f:
                return _Resp(f.status, f.read())
        except urllib.error.HTTPError as e:
            return _Resp(e.code, b"")


def make_session():
    s = requests.Session() if requests else UrllibSession()
    s.headers.update(HEADERS)
    return s

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "stageai" / "catalog" / "models.json"
OUT = ROOT / "stageai" / "static" / "models"
API = "https://api.polyhaven.com/files/{id}"
INFO = "https://api.polyhaven.com/info/{id}"
THUMB = "https://cdn.polyhaven.com/asset_img/thumbs/{id}.png?width=320&height=320"
HEADERS = {"User-Agent": "StageAI-model-fetch/1.0"}


def _mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _node_matrix(n: dict):
    if "matrix" in n:
        m = n["matrix"]  # column-major
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    tx, ty, tz = n.get("translation", [0, 0, 0])
    x, y, z, w = n.get("rotation", [0, 0, 0, 1])
    sx, sy, sz = n.get("scale", [1, 1, 1])
    r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[r[0][0] * sx, r[0][1] * sy, r[0][2] * sz, tx],
            [r[1][0] * sx, r[1][1] * sy, r[1][2] * sz, ty],
            [r[2][0] * sx, r[2][1] * sy, r[2][2] * sz, tz],
            [0, 0, 0, 1]]


def gltf_bounds(gltf: dict) -> tuple[list[float], list[float]]:
    """World-space bounding box from accessor min/max (no need to read the .bin)."""
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    I = [[1 if i == j else 0 for j in range(4)] for i in range(4)]

    def visit(idx: int, parent):
        n = gltf["nodes"][idx]
        m = _mat_mul(parent, _node_matrix(n))
        if "mesh" in n:
            for p in gltf["meshes"][n["mesh"]]["primitives"]:
                acc = gltf["accessors"][p["attributes"]["POSITION"]]
                a, b = acc["min"], acc["max"]
                for cx in (a[0], b[0]):
                    for cy in (a[1], b[1]):
                        for cz in (a[2], b[2]):
                            for i in range(3):
                                v = m[i][0] * cx + m[i][1] * cy + m[i][2] * cz + m[i][3]
                                lo[i] = min(lo[i], v); hi[i] = max(hi[i], v)
        for c in n.get("children", []):
            visit(c, m)

    scene = gltf["scenes"][gltf.get("scene", 0)]
    for r in scene["nodes"]:
        visit(r, I)
    return lo, hi


def check_size(mid: str, size: list[float], session) -> list[float]:
    """A few files are authored in other units (e.g. 10x too big). Poly Haven lists each model's real size
    (mm); when every side is off by the same factor, scale the file's own size by it."""
    try:
        dims = session.get(INFO.format(id=mid), timeout=30).json().get("dimensions")
    except Exception:  # network or JSON problem: keep the measured size
        return size
    if not dims or len(dims) != 3:
        return size
    real = [round(dims[0] / 1000, 4), round(dims[2] / 1000, 4), round(dims[1] / 1000, 4)]  # -> x, y-up, z
    if any(r <= 0 for r in real):
        return size
    # Compare sorted sizes: the listing's axis order isn't reliable, so only fix a uniform unit error.
    ratios = [r / s for r, s in zip(sorted(real), sorted(size)) if s > 0]
    if len(ratios) != 3:
        return size
    k = sorted(ratios)[1]
    if abs(k - 1) > 0.3 and all(abs(x / k - 1) < 0.15 for x in ratios):
        return [round(v * k, 4) for v in size]
    return size


def fetch(entry: dict, res: str, session, out: Path = OUT) -> str:
    mid = entry["id"]
    d = out / mid
    if (d / "meta.json").exists():
        meta = json.loads((d / "meta.json").read_text())
        if not meta.get("size_checked"):
            meta["dims"] = check_size(mid, meta["dims"], session); meta["size_checked"] = True
            (d / "meta.json").write_text(json.dumps(meta))
            return f"size {mid}  {meta['dims'][0]:.2f} x {meta['dims'][1]:.2f} x {meta['dims'][2]:.2f} m"
        return f"skip {mid}"
    files = session.get(API.format(id=mid), timeout=30).json()
    g = files["gltf"].get(res) or files["gltf"]["1k"]
    main = g["gltf"]
    d.mkdir(parents=True, exist_ok=True)
    todo = [(main["url"], f"{mid}.gltf")] + [(v["url"], k) for k, v in main.get("include", {}).items()]
    for url, rel in todo:
        dest = (d / rel).resolve()
        if not str(dest).startswith(str(d.resolve())):
            raise ValueError(f"unsafe path in {mid}: {rel}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = session.get(url, timeout=120)
        r.raise_for_status()
        dest.write_bytes(r.content)
    t = session.get(THUMB.format(id=mid), timeout=30)
    if t.ok:
        (d / "thumb.png").write_bytes(t.content)
    lo, hi = gltf_bounds(json.loads((d / f"{mid}.gltf").read_text()))
    size = [round(hi[i] - lo[i], 4) for i in range(3)]
    size = check_size(mid, size, session)
    (d / "meta.json").write_text(json.dumps({"id": mid, "dims": size, "min": lo, "max": hi, "res": res, "size_checked": True}))
    mb = sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) / 1e6
    return f"ok   {mid}  {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} m  {mb:.1f} MB"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--res", default="1k", choices=["1k", "2k"])
    ap.add_argument("--only", nargs="*", help="model ids to fetch")
    a = ap.parse_args()
    models = json.loads(CATALOG.read_text())["models"]
    if a.only:
        models = [m for m in models if m["id"] in a.only]
    OUT.mkdir(parents=True, exist_ok=True)
    s = make_session()
    failed = 0
    with ThreadPoolExecutor(6) as ex:
        for m, res in zip(models, ex.map(lambda m: _safe(m, a.res, s), models)):
            print(res, flush=True)
            failed += res.startswith("FAIL")
    print(f"\n{len(models) - failed} of {len(models)} models ready in {OUT}")
    return 1 if failed else 0


def _safe(m, res, s):
    try:
        return fetch(m, res, s)
    except Exception as e:  # keep going; report at the end
        return f"FAIL {m['id']}: {e}"


if __name__ == "__main__":
    sys.exit(main())
