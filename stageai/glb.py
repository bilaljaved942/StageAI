"""GLB validation, reconstructed-scene import and export verification."""
from __future__ import annotations

import io
import json
import math
import re
import struct
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import trimesh

MAX_IMPORT_BYTES = 150 * 1024 * 1024
MAX_EXPORT_BYTES = 300 * 1024 * 1024
MAX_MESH_NODES = 1500
MAX_TRIANGLES = 5_000_000
MIN_SCALE, MAX_SCALE = 1e-4, 1e4
MIN_SCENE_EXTENT, MAX_SCENE_EXTENT = 0.05, 500.0  # metres
UNSUPPORTED_EXTENSIONS = {
    "KHR_draco_mesh_compression": "Draco-compressed meshes",
    "KHR_texture_basisu": "KTX2/Basis textures",
    "EXT_meshopt_compression": "meshopt-compressed meshes",
}
# Whole-name match for room surfaces: "room_floor", "Wall 2", "room_wall_x_min",
# "ceiling" -- but not furniture such as "floor_lamp" or "wall-mounted_shelf".
STRUCTURE_RE = re.compile(
    r"^(\d+[_\- ])?(room|((room|scene)[_\- ]?)?(floor|ground|ceiling|walls?)"
    r"([_\- ]+(x|y|z|min|max|left|right|front|back|north|south|east|west|\d+))*)$", re.I)

CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942


class GLBError(Exception):
    def __init__(self, message: str, code: str = "invalid_glb", status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def parse_glb(data: bytes) -> dict:
    """Check the binary container and return the glTF JSON."""
    if len(data) < 20:
        raise GLBError("The file is too small to be a GLB.")
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise GLBError("Not a GLB file (missing 'glTF' header). Export a binary .glb, not .gltf.")
    if version != 2:
        raise GLBError(f"GLB version {version} is not supported; glTF 2.0 is required.")
    if length != len(data):
        raise GLBError(f"GLB declares {length} bytes but the file has {len(data)} (truncated or padded).")
    off = 12
    gltf = None
    bin_len = None
    while off < length:
        if off + 8 > length:
            raise GLBError("GLB chunk header is truncated.")
        clen, ctype = struct.unpack_from("<II", data, off)
        off += 8
        if off + clen > length:
            raise GLBError("GLB chunk runs past the end of the file.")
        if ctype == CHUNK_JSON and gltf is None:
            try:
                gltf = json.loads(data[off:off + clen].decode("utf-8").rstrip(" \x00"))
            except (UnicodeDecodeError, ValueError) as e:
                raise GLBError("GLB JSON chunk is not valid JSON.") from e
        elif ctype == CHUNK_BIN and bin_len is None:
            bin_len = clen
        off += clen
    if not isinstance(gltf, dict):
        raise GLBError("GLB has no JSON chunk.")
    ver = str(gltf.get("asset", {}).get("version", ""))
    if not ver.startswith("2"):
        raise GLBError("The glTF asset version is not 2.0.")
    required = set(gltf.get("extensionsRequired", []) or [])
    bad = [UNSUPPORTED_EXTENSIONS[e] for e in required if e in UNSUPPORTED_EXTENSIONS]
    if bad:
        raise GLBError(f"This GLB requires {', '.join(bad)}, which StageAI does not decode. "
                       "Re-export without compression.", "unsupported_extension")
    for i, b in enumerate(gltf.get("buffers", []) or []):
        if "uri" in b:
            raise GLBError("The GLB references an external buffer. Use a self-contained .glb.", "external_uri")
        if i == 0 and bin_len is not None and b.get("byteLength", 0) > bin_len:
            raise GLBError("Buffer is larger than the embedded binary chunk.")
    for im in gltf.get("images", []) or []:
        if "uri" in im:
            raise GLBError("The GLB references an external texture file. Use a self-contained .glb "
                           "with embedded textures.", "external_uri")
    return gltf


def _load_scene(data: bytes) -> trimesh.Scene:
    try:
        return trimesh.load(io.BytesIO(data), file_type="glb", force="scene", process=False)
    except Exception as e:  # trimesh raises many different types on bad data
        raise GLBError(f"The GLB could not be read: {str(e)[:200]}") from e


def _texture_count(gltf: dict) -> int:
    return len(gltf.get("images", []) or [])


@dataclass
class ImportedMesh:
    name: str
    mesh_name: str
    position: list[float]
    dimensions: list[float]
    structure: bool


@dataclass
class ImportResult:
    glb: bytes
    meshes: list[ImportedMesh]
    room: list[float]  # width, height, depth (metres)
    notes: list[str] = field(default_factory=list)
    triangles: int = 0
    textures: int = 0


def _safe_node_name(name: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", name or "mesh").strip("_") or "mesh"
    base = base[:80]
    out, i = base, 1
    while out in used:
        i += 1
        out = f"{base}_{i}"
    used.add(out)
    return out


def _pretty(name: str) -> str:
    n = re.sub(r"^\d+[_-]", "", name)
    n = n.replace("_", " ").replace("-", " ").strip()
    return (n[:1].upper() + n[1:]) if n else "Mesh"


def import_glb(data: bytes, scale: float = 1.0) -> ImportResult:
    """Validate, bake world transforms, apply metres-per-unit, recentre the
    scene (lowest point at Y=0) and give every mesh a bottom-centre pivot.
    Returns a normalized GLB whose node names are referenced by the scene."""
    if len(data) > MAX_IMPORT_BYTES:
        raise GLBError("The GLB is larger than 150 MB.", "too_large", 413)
    if not (isinstance(scale, (int, float)) and math.isfinite(scale) and MIN_SCALE <= scale <= MAX_SCALE):
        raise GLBError("Metres per unit must be between 0.0001 and 10,000.", "invalid_scale")
    gltf = parse_glb(data)
    mesh_nodes = sum(1 for n in gltf.get("nodes", []) or [] if "mesh" in n)
    if mesh_nodes > MAX_MESH_NODES:
        raise GLBError(f"The GLB has {mesh_nodes} mesh nodes; the limit is {MAX_MESH_NODES}.", "too_complex", 413)
    scene = _load_scene(data)
    notes: list[str] = []
    items: list[tuple[str, trimesh.Trimesh]] = []
    tri = 0
    skipped_empty = 0
    for node in scene.graph.nodes_geometry:
        T, gname = scene.graph[node]
        g = scene.geometry.get(gname)
        if not isinstance(g, trimesh.Trimesh):
            continue
        if len(g.faces) == 0 or len(g.vertices) == 0:
            skipped_empty += 1
            continue
        T = np.asarray(T, dtype=float)
        if not np.all(np.isfinite(T)):
            raise GLBError(f"Node '{node}' has a non-finite transform.", "non_finite")
        if not np.all(np.isfinite(g.vertices)):
            raise GLBError(f"Mesh '{node}' contains non-finite vertices.", "non_finite")
        m = g.copy()
        m.apply_transform(T)
        m.apply_scale(scale)
        tri += len(m.faces)
        if tri > MAX_TRIANGLES:
            raise GLBError(f"The GLB has more than {MAX_TRIANGLES:,} triangles.", "too_complex", 413)
        items.append((str(node), m))
    if skipped_empty:
        notes.append(f"{skipped_empty} empty mesh node(s) were skipped.")
    if not items:
        raise GLBError("The GLB contains no triangle meshes.", "no_meshes")
    if len(items) > MAX_MESH_NODES:
        raise GLBError(f"The GLB expands to {len(items)} meshes; the limit is {MAX_MESH_NODES}.", "too_complex", 413)
    lo = np.min([m.bounds[0] for _, m in items], axis=0)
    hi = np.max([m.bounds[1] for _, m in items], axis=0)
    ext = hi - lo
    if not np.all(np.isfinite(ext)) or ext.max() < MIN_SCENE_EXTENT or ext.max() > MAX_SCENE_EXTENT:
        raise GLBError(f"After scaling, the scene is {ext.max():.3g} m across. Check 'metres per unit' "
                       f"(the scene should be between {MIN_SCENE_EXTENT} and {MAX_SCENE_EXTENT:g} m).",
                       "invalid_scale")
    shift = np.array([-(lo[0] + hi[0]) / 2, -lo[1], -(lo[2] + hi[2]) / 2])
    out = trimesh.Scene()
    used: set[str] = {"world", "scene"}
    meshes: list[ImportedMesh] = []
    for node, m in items:
        m.apply_translation(shift)
        b = m.bounds
        pivot = np.array([(b[0][0] + b[1][0]) / 2, b[0][1], (b[0][2] + b[1][2]) / 2])
        m.apply_translation(-pivot)
        dims = np.maximum(b[1] - b[0], 1e-3)
        safe = _safe_node_name(node, used)
        out.add_geometry(m, node_name=safe, geom_name=safe)
        meshes.append(ImportedMesh(name=_pretty(node), mesh_name=safe,
                                   position=[round(float(v), 5) for v in pivot],
                                   dimensions=[round(float(v), 5) for v in dims],
                                   structure=bool(STRUCTURE_RE.search(node))))
    glb = out.export(file_type="glb")
    if len(meshes) > mesh_nodes and mesh_nodes:
        notes.append("Some multi-material meshes were split into several editable objects.")
    return ImportResult(glb=glb, meshes=meshes,
                        room=[float(ext[0]), float(ext[1]), float(ext[2])],
                        notes=notes, triangles=tri, textures=_texture_count(gltf))


def verify_export(data: bytes) -> dict:
    """Independent check of a browser-generated GLB before it is offered."""
    if len(data) > MAX_EXPORT_BYTES:
        raise GLBError("The exported GLB is too large.", "too_large", 413)
    gltf = parse_glb(data)
    scene = _load_scene(data)
    names = []
    tri = 0
    for node in scene.graph.nodes_geometry:
        T, gname = scene.graph[node]
        g = scene.geometry.get(gname)
        if not isinstance(g, trimesh.Trimesh) or len(g.faces) == 0:
            continue
        if not np.all(np.isfinite(g.vertices)) or not np.all(np.isfinite(T)):
            raise GLBError(f"Exported mesh '{node}' has non-finite values.", "non_finite")
        names.append(str(node))
        tri += len(g.faces)
    if not names:
        raise GLBError("The exported scene has no meshes.", "no_meshes")
    b = scene.bounds
    ext = (b[1] - b[0]).tolist() if b is not None else [0, 0, 0]
    if not (MIN_SCENE_EXTENT <= max(ext) <= MAX_SCENE_EXTENT):
        raise GLBError(f"The exported scene is {max(ext):.3g} m across, which is not a sensible size.",
                       "invalid_scale")
    named_nodes = [n.get("name") for n in gltf.get("nodes", []) or [] if n.get("name")]
    return {"meshes": len(names), "triangles": tri, "textures": _texture_count(gltf),
            "extent_m": [round(v, 3) for v in ext], "node_names": named_nodes[:2000]}


def read_metric_scale(layout_path) -> Optional[float]:
    try:
        v = float(json.loads(open(layout_path, encoding="utf-8").read()).get("estimated_metric_scale"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return v if math.isfinite(v) and MIN_SCALE <= v <= MAX_SCALE else None
