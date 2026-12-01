"""AI furniture designer: an LLM (Groq cloud when GROQ_API_KEY is set, otherwise
local Ollama, default qwen3:8b) turns a chat
request into a *parametric furniture spec*; the editor builds the 3D geometry
from that spec. Code checks normalize units, colours, counts and grounding so
a small model can't produce broken shapes. Saved designs form "My designs".
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Optional

import requests
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import storage

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("STAGEAI_LLM_MODEL", "qwen3:8b")
LLM_TIMEOUT = int(os.environ.get("STAGEAI_LLM_TIMEOUT", 240))
GROQ_URL = "https://api.groq.com/openai/v1"
CATALOG_FILE = Path(__file__).resolve().parent / "catalog" / "models.json"
MODELS_DIR = Path(__file__).resolve().parent / "static" / "models"
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
GROQ_MODEL = os.environ.get("STAGEAI_GROQ_MODEL", "openai/gpt-oss-120b")
MAX_LIBRARY = 500

TYPES = ("table", "desk", "chair", "stool", "bench", "sofa", "bed", "cabinet", "shelf", "lamp", "plant",
         "rug", "mirror", "custom")
MATERIALS = ("wood", "fabric", "leather", "metal", "glass", "stone", "plastic", "ceramic")
SHAPES = ("box", "rounded_box", "cylinder", "sphere", "cone")
GROUP_OF = {"plant": "decor", "rug": "decor", "lamp": "decor", "mirror": "decor"}

# Typical sizes (w, h, d) used when the model gives nothing sensible.
DEFAULT_DIMS = {
    "table": (1.4, 0.75, 0.85), "desk": (1.3, 0.75, 0.65), "chair": (0.5, 0.85, 0.55), "stool": (0.4, 0.45, 0.4),
    "bench": (1.2, 0.45, 0.4), "sofa": (2.0, 0.85, 0.9), "bed": (1.6, 1.0, 2.1), "cabinet": (1.0, 0.8, 0.45),
    "shelf": (0.9, 1.8, 0.32), "lamp": (0.4, 1.6, 0.4), "plant": (0.5, 1.1, 0.5), "rug": (2.0, 0.012, 1.4),
    "mirror": (0.7, 1.0, 0.04), "custom": (1.0, 1.0, 1.0),
}
NAMED_COLORS = {
    "white": "#f2f0eb", "off-white": "#ece7dc", "cream": "#eadfc8", "ivory": "#efe8d6", "beige": "#d8c7a6",
    "sand": "#cdb58e", "grey": "#8d918f", "gray": "#8d918f", "light grey": "#c3c6c3", "light gray": "#c3c6c3",
    "dark grey": "#4b4f4f", "dark gray": "#4b4f4f", "charcoal": "#3a3d3e", "black": "#222222", "brown": "#7a5236",
    "oak": "#c19a6b", "light oak": "#d3b48a", "walnut": "#6b4a32", "teak": "#9c6b3c", "pine": "#d9b77e",
    "cherry": "#8b3f2a", "mahogany": "#6a2e21", "ash": "#cdb998", "birch": "#e0c9a0", "espresso": "#3d2b22",
    "red": "#b5443b", "terracotta": "#c46a45", "orange": "#d9823b", "mustard": "#d0a23a", "yellow": "#e3c34a",
    "olive": "#6f7340", "green": "#4f7a4a", "sage": "#9caf88", "emerald": "#2f7a5a", "teal": "#2f7579",
    "blue": "#3f6ea5", "navy": "#283a5c", "light blue": "#9fc3dd", "purple": "#6c4f8a", "lavender": "#b6a6d2",
    "pink": "#e0a1a9", "blush": "#e7c0bb", "gold": "#c9a64a", "brass": "#b89650", "silver": "#c0c4c6",
    "chrome": "#d7dadc", "copper": "#b06d45", "marble": "#e6e3de", "concrete": "#9a9a95", "glass": "#cfe7ef",
    "tan": "#c09a6b", "rattan": "#c8a46b", "natural": "#cba982",
}
MATERIAL_DEFAULT = {"wood": "#a0744f", "fabric": "#8d958f", "leather": "#7a4a2e", "metal": "#3a3d3e",
                    "glass": "#cfe7ef", "stone": "#d8d4cc", "plastic": "#e8e6e1", "ceramic": "#e6ddd0"}


class DesignerError(Exception):
    def __init__(self, message: str, code: str = "designer_error", fix: str = "", status: int = 503):
        super().__init__(message)
        self.message, self.code, self.fix, self.status = message, code, fix, status


# ------------------------------------------------------------------ schema

class Part(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(default="Part", max_length=60)
    shape: Literal["box", "rounded_box", "cylinder", "sphere", "cone"] = "box"
    size: list[float] = Field(min_length=3, max_length=3)       # w, h, d (metres)
    position: list[float] = Field(min_length=3, max_length=3)   # centre, metres
    rotation: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    color: str = "#a0744f"
    material: Literal["wood", "fabric", "leather", "metal", "glass", "stone", "plastic", "ceramic"] = "wood"


class Options(BaseModel):
    model_config = ConfigDict(extra="ignore")
    top_shape: Literal["rect", "round", "oval"] = "rect"
    legs: Literal["four", "pedestal", "trestle", "plinth", "none", "star"] = "four"
    seats: int = 3
    arms: bool = True
    back: bool = True
    upholstered: bool = True
    drawers: int = 0
    doors: int = 0
    shelves: int = 4
    headboard: bool = True
    pillows: int = 2
    shade: Literal["drum", "cone", "globe"] = "drum"
    pattern: Literal["plain", "border", "stripes"] = "plain"
    books: bool = True
    elevation: float = 0.0  # metres above the floor (wall shelves, mirrors)


class Colors(BaseModel):
    model_config = ConfigDict(extra="ignore")
    main: str = "#a0744f"
    secondary: str = "#3a3d3e"
    accent: str = "#c9a64a"


class DesignSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(default="Custom piece", min_length=1, max_length=80)
    type: Literal["table", "desk", "chair", "stool", "bench", "sofa", "bed", "cabinet", "shelf", "lamp", "plant",
                  "rug", "mirror", "custom"] = "custom"
    width: float = 1.0
    height: float = 1.0
    depth: float = 1.0
    material: Literal["wood", "fabric", "leather", "metal", "glass", "stone", "plastic", "ceramic"] = "wood"
    colors: Colors = Field(default_factory=Colors)
    options: Options = Field(default_factory=Options)
    parts: list[Part] = Field(default_factory=list, max_length=40)
    summary: str = Field(default="", max_length=300)
    model: Optional[str] = Field(default=None, max_length=64)  # ready-made model id (catalog), else built from shapes
    tint: Optional[str] = Field(default=None, max_length=7)    # recolour for a ready-made model, "#rrggbb"

    @field_validator("width", "height", "depth")
    @classmethod
    def _dim(cls, v: float) -> float:
        if v is None or not math.isfinite(float(v)) or v <= 0 or v > 20:
            raise ValueError("dimensions must be between 0 and 20 m")
        return float(v)


# ------------------------------------------------------------- ready-made models

def _catalog_stamp() -> float:
    try:
        return max([CATALOG_FILE.stat().st_mtime] + [f.stat().st_mtime for f in MODELS_DIR.glob("*/meta.json")])
    except OSError:
        return 0.0


@lru_cache(maxsize=4)
def _catalog_cached(stamp: float) -> tuple[dict, ...]:
    try:
        entries = json.loads(CATALOG_FILE.read_text())["models"]
    except (OSError, ValueError, KeyError):
        return ()
    out = []
    for m in entries:
        meta = MODELS_DIR / m["id"] / "meta.json"
        if not MODEL_ID_RE.match(m["id"]):
            continue
        try:
            if meta.exists():
                dims = [float(x) for x in json.loads(meta.read_text())["dims"]]
            elif os.environ.get("STAGEAI_WEB") and m.get("dims"):  # web build: models are on the static site
                dims = [float(x) for x in m["dims"]]
            else:
                continue
        except (OSError, ValueError, KeyError):
            continue
        out.append({**m, "dims": dims, "url": f"models/{m['id']}/{m['id']}.gltf", "thumb": f"models/{m['id']}/thumb.png"})
    return tuple(out)


def catalog() -> list[dict]:
    """Ready-made models (Poly Haven, CC0) that are downloaded on this computer."""
    return list(_catalog_cached(_catalog_stamp()))


TYPE_WORDS = {
    "sofa": "sofa couch settee loveseat", "chair": "chair armchair seat recliner lounge", "stool": "stool ottoman pouf footstool",
    "bench": "bench", "table": "table coffee dining side console", "desk": "desk office study workstation",
    "bed": "bed bedroom daybed", "cabinet": "cabinet dresser drawers drawer nightstand sideboard cupboard commode chest",
    "shelf": "shelf shelves bookcase bookshelf rack", "lamp": "lamp light lighting chandelier pendant",
    "plant": "plant plants potted greenery", "mirror": "mirror",
}


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2}


def shortlist(text: str, keep: Optional[str] = None, limit: int = 12) -> list[dict]:
    """The catalogue entries most related to the request, so the prompt stays small (free API limits)."""
    want = _words(text)
    scored = []
    for m in catalog():
        hay = _words(" ".join([m["name"], m["type"], m["category"], " ".join(m.get("tags", [])), TYPE_WORDS.get(m["type"], "")]))
        score = len(want & hay) + (5 if m["id"] == keep else 0)
        if score:
            scored.append((score, m))
    scored.sort(key=lambda t: -t[0])
    return [m for _, m in scored[:limit]]


def catalog_prompt(text: str = "", keep: Optional[str] = None) -> str:
    items = shortlist(text, keep) if text else catalog()
    if not items:
        return ("\n\nNo ready-made model matches this request: set \"model\" to \"\" and \"tint\" to \"\"."
                if catalog() else "")
    lines = [f"{m['id']} | {m['name']} | {m['type']} | {m['dims'][0]:.2f}x{m['dims'][1]:.2f}x{m['dims'][2]:.2f}"
             for m in items]
    return ("\n\nREADY-MADE MODELS (real, detailed 3D models; id | name | type | width x height x depth m):\n"
            + "\n".join(lines) +
            "\n\nIf one of these is the same KIND of furniture the user wants (sofa for a sofa, armchair for an armchair, "
            "table for a table...), set \"model\" to its id even if the style is not exact: a real model looks far better than "
            "a piece built from shapes. Pick the closest style, and use \"tint\" for the colour they ask for. Keep its size unless the user asks for a "
            "different size. Set \"tint\" to a hex colour ONLY if the user asks for a colour, otherwise \"\" "
            "(keeps the model's real look). If nothing fits (e.g. a fridge when no fridge is listed), set \"model\" "
            "to \"\" and describe the piece with type/options as usual. During a change request keep the same "
            "model unless the user asks for a different piece.")


# ------------------------------------------------------------- normalizing

def to_hex(value: Any, fallback: str) -> str:
    if isinstance(value, str):
        v = value.strip().lower()
        if re.fullmatch(r"#?[0-9a-f]{6}", v):
            return "#" + v.lstrip("#")
        if re.fullmatch(r"#?[0-9a-f]{3}", v):
            v = v.lstrip("#")
            return "#" + "".join(c * 2 for c in v)
        if v in NAMED_COLORS:
            return NAMED_COLORS[v]
        for name in sorted(NAMED_COLORS, key=len, reverse=True):  # "light oak wood" -> oak
            if re.search(rf"\b{re.escape(name)}\b", v):
                return NAMED_COLORS[name]
    return fallback


def _num(v: Any, default: float) -> float:
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _unit_factor(values: list[float]) -> float:
    """Small models often answer in cm or mm. Furniture is under ~6 m."""
    biggest = max([abs(v) for v in values] or [0])
    if biggest > 600:
        return 0.001
    if biggest > 12:
        return 0.01
    return 1.0


def normalize(raw: dict, base: Optional[DesignSpec] = None) -> tuple[DesignSpec, list[str]]:
    """Turn loose model output into a valid, grounded spec. Returns notes on
    every correction so nothing is silently invented. With ``base`` (a change
    request), anything the model leaves out keeps its current value."""
    if not isinstance(raw, dict):
        raise DesignerError("The AI answer was not a JSON object.", "bad_output", status=502)
    notes: list[str] = []
    t = str(raw.get("type", "custom")).lower().strip()
    t = {"dining table": "table", "coffee table": "table", "side table": "table", "armchair": "chair",
         "nightstand": "cabinet", "dresser": "cabinet", "sideboard": "cabinet", "wardrobe": "cabinet",
         "tv stand": "cabinet", "bookshelf": "shelf", "bookcase": "shelf", "ottoman": "stool", "pouf": "stool",
         "couch": "sofa", "floor lamp": "lamp", "table lamp": "lamp"}.get(t, t)
    if t not in TYPES:
        if base is not None:
            t = base.type
        else:
            notes.append(f"Unknown type '{t}' was built from free-form parts.")
            t = "custom"
    if base is not None and raw.get("type") is None:
        t = base.type
    cat = {m["id"]: m for m in catalog()}
    model_id = raw.get("model") if "model" in raw else (base.model if base is not None else None)
    model_id = str(model_id).strip() if model_id else None
    if model_id and model_id not in cat:  # forgive case changes or the model's name instead of its id
        key = model_id.lower()
        model_id = next((i for i, m in cat.items() if key in (i.lower(), m["name"].lower())), model_id)
    if model_id and model_id not in cat:
        notes.append("The AI picked a ready-made model that isn't downloaded, so it was built from shapes.")
        model_id = None
    entry = cat.get(model_id) if model_id else None
    if entry and entry["type"] in TYPES:
        t = entry["type"]
    dims_raw = [_num(raw.get(k), 0) for k in ("width", "height", "depth")]
    f = _unit_factor(dims_raw)
    if f != 1.0:
        notes.append(f"Sizes looked like {'millimetres' if f == 0.001 else 'centimetres'} and were converted to metres.")
    dd = (base.width, base.height, base.depth) if base is not None and base.type == t else DEFAULT_DIMS[t]
    dims = []
    for v, d, label in zip(dims_raw, dd, ("width", "height", "depth")):
        v = abs(v) * f
        if not (0.01 <= v <= 8):
            if base is None:
                notes.append(f"Missing or unrealistic {label}; used a typical {d} m.")
            v = d
        dims.append(round(v, 3))
    material = str(raw.get("material", base.material if base else "wood")).lower()
    if material not in MATERIALS:
        material = "fabric" if t in ("sofa", "bed") else "wood"
    c = raw.get("colors") if isinstance(raw.get("colors"), dict) else {}
    bc = base.colors if base is not None else None
    colors = Colors(main=to_hex(c.get("main"), bc.main if bc else MATERIAL_DEFAULT[material]),
                    secondary=to_hex(c.get("secondary"), bc.secondary if bc else "#3a3d3e"),
                    accent=to_hex(c.get("accent"), bc.accent if bc else "#c9a64a"))
    o = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    opts = base.options.model_copy() if base is not None and base.type == t else Options()
    data = opts.model_dump()
    for k, default in data.items():
        if k not in o:
            continue
        v = o[k]
        if isinstance(default, bool):
            data[k] = bool(v) if not isinstance(v, str) else v.lower() in ("true", "yes", "1")
        elif isinstance(default, int):
            data[k] = int(_num(v, default))
        elif isinstance(default, float):
            data[k] = _num(v, default)
        else:
            data[k] = str(v).lower()
    lim = {"seats": (1, 5), "drawers": (0, 8), "doors": (0, 4), "shelves": (1, 8), "pillows": (0, 4)}
    for k, (a, b) in lim.items():
        if not a <= data[k] <= b:
            data[k] = min(b, max(a, data[k]))
            notes.append(f"{k} limited to {data[k]}.")
    data["elevation"] = min(3.0, max(0.0, data["elevation"] * (f if data["elevation"] > 3 else 1)))
    for k, allowed in (("top_shape", ("rect", "round", "oval")), ("legs", ("four", "pedestal", "trestle", "plinth", "none", "star")),
                       ("shade", ("drum", "cone", "globe")), ("pattern", ("plain", "border", "stripes"))):
        if data[k] not in allowed:
            data[k] = getattr(Options(), k)
    if t == "table" and data["top_shape"] == "round" and not entry:
        dims[2] = dims[0] = round(max(dims[0], dims[2]), 3)
    tint = None
    if entry:
        nat = entry["dims"]
        same = base is not None and base.model == model_id
        start = [base.width, base.height, base.depth] if same else nat
        dims = []
        for i, v in enumerate(dims_raw):
            v = abs(v) * f
            v = v if 0.01 <= v <= 8 else start[i]
            dims.append(round(nat[i] * min(1.35, max(0.75, v / nat[i])), 3))  # keep the model's proportions
        tv = raw.get("tint") if "tint" in raw else (base.tint if same else None)
        tint = to_hex(tv, "") or None if tv else None
    if not entry and cat and base is None:
        notes.append("No ready-made 3D model matches this, so it was built from simple shapes.")
    parts: list[Part] = []
    if t == "custom" and not entry:
        parts = normalize_parts(raw.get("parts"), f, material, colors, notes)
        if not parts and base is not None and base.parts:
            parts = [p.model_copy() for p in base.parts]
        if not parts:
            raise DesignerError("The AI didn't describe any parts for this piece. Try describing it differently.",
                                "bad_output", status=502)
        lo = [min(p.position[i] - p.size[i] / 2 for p in parts) for i in range(3)]
        hi = [max(p.position[i] + p.size[i] / 2 for p in parts) for i in range(3)]
        dims = [round(max(0.02, hi[i] - lo[i]), 3) for i in range(3)]
    spec = DesignSpec(name=str(raw.get("name") or "Custom piece")[:80], type=t, width=dims[0], height=dims[1],
                      depth=dims[2], material=material, colors=colors, options=Options(**data), parts=parts,
                      summary=str(raw.get("summary") or "")[:300], model=model_id if entry else None, tint=tint)
    return spec, notes


def normalize_parts(raw_parts: Any, f: float, material: str, colors: Colors, notes: list[str]) -> list[Part]:
    if not isinstance(raw_parts, list):
        return []
    vals = []
    for p in raw_parts[:40]:
        if isinstance(p, dict):
            vals += [_num(x, 0) for x in (p.get("size") or [])] + [_num(x, 0) for x in (p.get("position") or [])]
    pf = _unit_factor(vals) if f == 1.0 else f
    if f == 1.0 and pf != 1.0:
        notes.append(f"Part sizes looked like {'millimetres' if pf == 0.001 else 'centimetres'} and were converted to metres.")
    parts = []
    for p in raw_parts[:40]:
        if not isinstance(p, dict):
            continue
        size = [abs(_num(x, 0)) * pf for x in (list(p.get("size") or []) + [0, 0, 0])[:3]]
        pos = [_num(x, 0) * pf for x in (list(p.get("position") or []) + [0, 0, 0])[:3]]
        if min(size) <= 0.001 or max(size) > 8:
            continue
        rot = [max(-180.0, min(180.0, _num(x, 0))) for x in (list(p.get("rotation") or []) + [0, 0, 0])[:3]]
        mat = str(p.get("material", material)).lower()
        mat = mat if mat in MATERIALS else material
        shape = str(p.get("shape", "box")).lower()
        parts.append(Part(name=str(p.get("name") or "Part")[:60], shape=shape if shape in SHAPES else "box",
                          size=[round(v, 4) for v in size], position=[round(v, 4) for v in pos], rotation=rot,
                          color=to_hex(p.get("color"), colors.main), material=mat))
    if parts:
        floor = min(p.position[1] - p.size[1] / 2 for p in parts)
        cx = sum(p.position[0] for p in parts) / len(parts)
        cz = sum(p.position[2] for p in parts) / len(parts)
        if abs(floor) > 0.005:
            notes.append("Parts were moved so the piece stands on the floor.")
        for p in parts:
            p.position = [round(p.position[0] - cx, 4), round(p.position[1] - floor, 4), round(p.position[2] - cz, 4)]
    return parts


# ------------------------------------------------------------------ prompt

SYSTEM_PROMPT = """You are StageAI's furniture designer. The user describes a piece of furniture or decor and you
answer with ONE JSON object (no prose) that a 3D program will build.

Fields:
- name: short product-style name (e.g. "Round oak dining table").
- type: one of table, desk, chair, stool, bench, sofa, bed, cabinet, shelf, lamp, plant, rug, mirror, custom.
  Map things: dining/coffee/side/console table -> table; armchair/dining chair/office chair -> chair;
  ottoman/pouf -> stool; nightstand/dresser/sideboard/wardrobe/tv stand/chest -> cabinet;
  bookcase/bookshelf/wall shelf -> shelf; floor or table lamp -> lamp. Use custom ONLY if nothing fits.
- width, height, depth: real overall size in METRES (width = left-right, depth = front-back).
- material: main material, one of wood, fabric, leather, metal, glass, stone, plastic, ceramic.
- colors: {"main": "#rrggbb", "secondary": "#rrggbb", "accent": "#rrggbb"} as hex codes.
  main = body/top/upholstery, secondary = legs/frame/base, accent = handles/details.
  For lamps: main = SHADE colour, secondary = pole and base, accent = metal trim (brass, chrome...).
  Put a named finish where it belongs: "brass lamp" -> brass (#b5964f) pole or trim, not a silver shade.
- options (only the ones that matter for the type):
  top_shape rect|round|oval (tables, stools), legs four|pedestal|trestle|plinth|none|star,
  seats 1-5 (sofa, bench), arms true|false, back true|false, upholstered true|false,
  drawers 0-8 and doors 0-4 (cabinet, desk), shelves 1-8 (shelf, cabinet open shelves),
  headboard true|false and pillows 0-4 (bed), shade drum|cone|globe (lamp),
  pattern plain|border|stripes (rug), books true|false (shelf), elevation metres above floor (wall items).
- parts: ONLY for type custom: up to 30 parts {name, shape box|rounded_box|cylinder|sphere|cone,
  size [w,h,d] metres, position [x,y,z] metres = CENTRE of the part, y up, the floor is y=0,
  rotation [x,y,z] degrees, color hex, material}.
- summary: one friendly sentence telling the user what you made or changed.

Typical sizes (m): dining table 1.6x0.75x0.9, coffee table 1.1x0.42x0.6, side table 0.5x0.55x0.5,
dining chair 0.46x0.88x0.52, armchair 0.8x0.9x0.85, sofa 3-seat 2.1x0.85x0.92, bed double 1.6x1.0x2.1,
nightstand 0.5x0.55x0.4, dresser 1.2x0.85x0.5, wardrobe 1.2x2.1x0.6, bookcase 0.9x1.9x0.32,
desk 1.3x0.75x0.65, floor lamp 0.45x1.6x0.45, rug 2.4x0.01x1.7.

If the user asks for a nicer, more stylish or attractive look, pick a refined colour scheme (e.g. linen shade,
dark bronze pole, brass accent) and fitting options; the 3D program adds the fine details itself.

When the user asks for a change ("make it taller", "darker wood", "add drawers"), start from the CURRENT
design you are given, change only what they asked, and keep everything else the same.

Example answer for "a cosy mustard armchair with wooden legs":
{"name":"Mustard lounge armchair","type":"chair","width":0.8,"height":0.9,"depth":0.85,"material":"fabric",
"colors":{"main":"#d0a23a","secondary":"#7a5236","accent":"#c9a64a"},
"options":{"arms":true,"back":true,"upholstered":true,"legs":"four"},"parts":[],
"summary":"I made a cosy mustard armchair with wooden legs."}"""


def _llm_schema() -> dict:
    part = {"type": "object", "properties": {
        "name": {"type": "string"}, "shape": {"type": "string", "enum": list(SHAPES)},
        "size": {"type": "array", "items": {"type": "number"}}, "position": {"type": "array", "items": {"type": "number"}},
        "rotation": {"type": "array", "items": {"type": "number"}}, "color": {"type": "string"},
        "material": {"type": "string", "enum": list(MATERIALS)}}, "required": ["name", "shape", "size", "position", "color"]}
    return {"type": "object", "properties": {
        "name": {"type": "string"}, "type": {"type": "string", "enum": list(TYPES)},
        "width": {"type": "number"}, "height": {"type": "number"}, "depth": {"type": "number"},
        "material": {"type": "string", "enum": list(MATERIALS)},
        "colors": {"type": "object", "properties": {"main": {"type": "string"}, "secondary": {"type": "string"},
                                                     "accent": {"type": "string"}}, "required": ["main"]},
        "options": {"type": "object", "properties": {
            "top_shape": {"type": "string", "enum": ["rect", "round", "oval"]},
            "legs": {"type": "string", "enum": ["four", "pedestal", "trestle", "plinth", "none", "star"]},
            "seats": {"type": "integer"}, "arms": {"type": "boolean"}, "back": {"type": "boolean"},
            "upholstered": {"type": "boolean"}, "drawers": {"type": "integer"}, "doors": {"type": "integer"},
            "shelves": {"type": "integer"}, "headboard": {"type": "boolean"}, "pillows": {"type": "integer"},
            "shade": {"type": "string", "enum": ["drum", "cone", "globe"]},
            "pattern": {"type": "string", "enum": ["plain", "border", "stripes"]},
            "books": {"type": "boolean"}, "elevation": {"type": "number"}}},
        "parts": {"type": "array", "items": part}, "summary": {"type": "string"},
        "model": {"type": "string"}, "tint": {"type": "string"}},
        "required": ["name", "type", "width", "height", "depth", "material", "colors", "summary"]}


# ------------------------------------------------------------------ LLM

_lock = threading.Lock()


def _groq_key() -> str:
    return os.environ.get("GROQ_API_KEY", "").strip()


def active_model() -> str:
    return f"groq/{GROQ_MODEL}" if _groq_key() else MODEL


def _groq_status() -> dict:
    base = {"model": active_model(), "url": GROQ_URL}
    try:
        r = requests.get(f"{GROQ_URL}/models", timeout=8, headers={"Authorization": f"Bearer {_groq_key()}"})
    except requests.RequestException:
        return {**base, "available": False, "message": "Groq could not be reached.", "fix": "Check your internet connection"}
    if r.status_code in (401, 403):
        return {**base, "available": False, "message": "The Groq key was rejected.",
                "fix": "Put a valid GROQ_API_KEY in stageai/.env and restart"}
    if r.status_code != 200:
        return {**base, "available": False, "message": f"Groq returned an error ({r.status_code}).", "fix": "Try again later"}
    ids = [m.get("id") for m in r.json().get("data", [])]
    if GROQ_MODEL not in ids:
        return {**base, "available": False, "message": f"Groq has no model {GROQ_MODEL}.",
                "fix": "Set STAGEAI_GROQ_MODEL in .env to a model listed at console.groq.com"}
    return {**base, "available": True, "message": "Ready", "fix": ""}


def status() -> dict:
    if _groq_key():
        return _groq_status()
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        r.raise_for_status()
        names = [m.get("name") for m in r.json().get("models", [])]
    except (requests.RequestException, ValueError):
        return {"available": False, "model": MODEL, "url": OLLAMA_URL,
                "message": "Ollama is not running.", "fix": "Install Ollama from ollama.com, then run: ollama serve"}
    if MODEL not in names and f"{MODEL}:latest" not in names:
        return {"available": False, "model": MODEL, "url": OLLAMA_URL,
                "message": f"The model {MODEL} is not downloaded.", "fix": f"Run: ollama pull {MODEL}"}
    return {"available": True, "model": MODEL, "url": OLLAMA_URL, "message": "Ready", "fix": ""}


def _parse_json(content: str) -> dict:
    content = re.sub(r"<think>.*?</think>", "", content or "", flags=re.S).strip()
    try:
        return json.loads(content)
    except ValueError:
        m = re.search(r"\{.*\}", content, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                pass
    raise DesignerError("The AI answer was not valid JSON.", "bad_output", "Try again or rephrase.", 502)


def _call_groq(messages: list[dict], schema: dict, _retry: bool = True) -> dict:
    """Groq's OpenAI-style chat API in JSON mode; the schema goes in the system message."""
    msgs = [dict(m) for m in messages]
    hint = "Answer with one JSON object that follows this JSON schema:\n" + json.dumps(schema)
    if msgs and msgs[0]["role"] == "system":
        msgs[0]["content"] += "\n\n" + hint
    else:
        msgs.insert(0, {"role": "system", "content": hint})
    try:
        r = requests.post(f"{GROQ_URL}/chat/completions", timeout=min(LLM_TIMEOUT, 90),
                          headers={"Authorization": f"Bearer {_groq_key()}"},
                          json={"model": GROQ_MODEL, "messages": msgs, "temperature": 0.3,
                                "response_format": {"type": "json_object"}})
    except requests.Timeout as e:
        raise DesignerError("Groq took too long to answer.", "timeout", "Try again.", 504) from e
    except requests.RequestException as e:
        raise DesignerError("Could not reach Groq.", "llm_unavailable", "Check your internet connection.") from e
    if r.status_code == 429 and _retry:
        try:
            wait = float(r.headers.get("retry-after", "0"))
        except ValueError:
            wait = 0
        if 0 < wait <= 12:
            time.sleep(wait)
            return _call_groq(messages, schema, _retry=False)
    if r.status_code == 429:
        raise DesignerError("The free Groq limit was reached for now.", "rate_limited", "Wait a minute and try again.", 429)
    if r.status_code in (401, 403):
        raise DesignerError("The Groq key was rejected.", "llm_unavailable",
                            "Put a valid GROQ_API_KEY in stageai/.env and restart.")
    if r.status_code != 200:
        raise DesignerError(f"Groq returned an error: {r.text[:200]}", "llm_error", "Try again or rephrase.", 502)
    return _parse_json(r.json()["choices"][0]["message"].get("content", ""))


def call_llm(messages: list[dict], schema: Optional[dict] = None) -> dict:
    if _groq_key():
        return _call_groq(messages, schema or _llm_schema())
    try:
        r = requests.post(f"{OLLAMA_URL}/api/chat", timeout=LLM_TIMEOUT, json={
            "model": MODEL, "stream": False, "think": False, "format": schema or _llm_schema(),
            "options": {"temperature": 0.3, "num_ctx": 8192}, "messages": messages})
    except requests.Timeout as e:
        raise DesignerError("The AI took too long to answer.", "timeout", "Try a shorter request.", 504) from e
    except requests.RequestException as e:
        st = status()
        raise DesignerError(f"Could not reach the local AI ({st['message']})", "llm_unavailable", st["fix"]) from e
    if r.status_code != 200:
        st = status()
        raise DesignerError(f"The local AI returned an error: {r.text[:200]}", "llm_error", st["fix"], 502)
    return _parse_json(r.json().get("message", {}).get("content", ""))


NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}


def _count(pattern: str, text: str) -> Optional[int]:
    m = re.search(rf"\b(\d|one|two|three|four|five|six|seven|eight)[\s-]*{pattern}", text)
    if not m:
        return None
    v = m.group(1)
    return int(v) if v.isdigit() else NUM_WORDS[v]


def apply_prompt_hints(spec: DesignSpec, prompt: str, notes: list[str], sizing: bool = True) -> DesignSpec:
    """Code check: explicit words in the request beat the model's guess.
    Earlier turns are re-applied with ``sizing=False`` so a later "make it
    darker" can't lose "round", while later size changes are respected."""
    t = prompt.lower()
    o = spec.options
    changed = []
    if spec.type in ("table", "stool", "rug"):
        if re.search(r"\b(round|circular|circle)\b", t) and o.top_shape != "round":
            o.top_shape = "round"; changed.append("round top")
        elif re.search(r"\boval\b", t) and o.top_shape != "oval":
            o.top_shape = "oval"; changed.append("oval top")
        elif re.search(r"\b(square|rectangular)\b", t) and o.top_shape != "rect":
            o.top_shape = "rect"; changed.append("rectangular top")
    if spec.type == "lamp":
        for shade in ("cone", "globe", "drum"):
            if re.search(rf"\b{shade}\b", t) and o.shade != shade:
                o.shade = shade; changed.append(f"{shade} shade")
    if spec.type == "rug":
        for pat in ("stripes", "border"):
            if re.search(rf"\b{pat[:6]}", t) and o.pattern != pat:
                o.pattern = pat; changed.append(f"{pat} pattern")
    if re.search(r"\bpedestal\b", t) and o.legs != "pedestal":
        o.legs = "pedestal"; changed.append("pedestal base")
    if re.search(r"\btrestle\b", t) and o.legs != "trestle":
        o.legs = "trestle"; changed.append("trestle legs")
    if re.search(r"\b(office chair|swivel|star base)\b", t) and spec.type == "chair" and o.legs != "star":
        o.legs = "star"; changed.append("swivel star base")
    if re.search(r"\b(armless|no arms|without arms)\b", t) and o.arms:
        o.arms = False; changed.append("no arms")
    if re.search(r"\b(backless|no back|without (a )?back)\b", t) and o.back:
        o.back = False; changed.append("no back")
    for key, pat, lim in (("drawers", r"drawers?", 8), ("doors", r"doors?", 4), ("shelves", r"shel(f|ves)", 8),
                          ("seats", r"(seats?|seater)", 5), ("pillows", r"pillows?", 4)):
        n = _count(pat, t)
        if n is not None and 0 <= n <= lim and getattr(o, key) != n:
            setattr(o, key, n); changed.append(f"{n} {key}")
    if spec.type == "table" and sizing:
        people = _count(r"(people|persons|guests|seats|seater)", t)
        m = re.search(r"\bfor (\d|two|four|six|eight)\b", t)
        people = people or (int(m.group(1)) if m and m.group(1).isdigit() else NUM_WORDS.get(m.group(1)) if m else None)
        if people and spec.height > 0.6:  # dining height: size the top for the guests
            if o.top_shape == "round":
                d = {2: 0.8, 4: 1.1, 6: 1.4, 8: 1.6}.get(people, 1.1)
                spec.width = spec.depth = d
            else:
                spec.width = {2: 0.8, 4: 1.4, 6: 1.8, 8: 2.2}.get(people, spec.width)
            changed.append(f"sized for {people}")
    if spec.type == "table" and o.top_shape == "round":
        spec.width = spec.depth = max(spec.width, spec.depth)
    if changed and sizing:
        notes.append("Matched your request: " + ", ".join(changed) + ".")
    return spec


PARTS_PROMPT = """Describe the object as 3D parts for a simple modelling program. Units are METRES. Y is up and the
floor is y=0. position is the CENTRE of each part, size is [width, height, depth]. Use 4 to 25 parts, hex colours.
Example for "a simple stool": {"parts":[
{"name":"Seat","shape":"cylinder","size":[0.35,0.04,0.35],"position":[0,0.43,0],"color":"#a0744f","material":"wood"},
{"name":"Leg 1","shape":"box","size":[0.03,0.41,0.03],"position":[-0.12,0.205,-0.12],"color":"#5a3f2c","material":"wood"},
{"name":"Leg 2","shape":"box","size":[0.03,0.41,0.03],"position":[0.12,0.205,-0.12],"color":"#5a3f2c","material":"wood"},
{"name":"Leg 3","shape":"box","size":[0.03,0.41,0.03],"position":[-0.12,0.205,0.12],"color":"#5a3f2c","material":"wood"},
{"name":"Leg 4","shape":"box","size":[0.03,0.41,0.03],"position":[0.12,0.205,0.12],"color":"#5a3f2c","material":"wood"}]}
Answer with JSON only."""


def _parts_schema() -> dict:
    part = _llm_schema()["properties"]["parts"]["items"]
    return {"type": "object", "properties": {"parts": {"type": "array", "items": part, "minItems": 3}},
            "required": ["parts"]}


def ask_for_parts(raw: dict, prompt: str) -> dict:
    """Second, simpler call for free-form ("custom") pieces."""
    size = f"about {raw.get('width')} x {raw.get('height')} x {raw.get('depth')} m" if raw.get("width") else ""
    out = call_llm([{"role": "system", "content": PARTS_PROMPT},
                    {"role": "user", "content": f"Object: {raw.get('name') or prompt}. {size}. Request: {prompt}"}],
                   schema=_parts_schema())
    raw = dict(raw)
    raw["parts"] = out.get("parts", [])
    return raw


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatRequest(BaseModel):
    messages: list[ChatTurn] = Field(min_length=1, max_length=30)
    current: Optional[DesignSpec] = None


def design(req: ChatRequest) -> dict:
    """One chat turn: last user message (+ current design) -> new spec."""
    user_turns = [m for m in req.messages if m.role == "user"]
    if not user_turns or not user_turns[-1].content.strip():
        raise DesignerError("Describe the furniture you want.", "empty_prompt", status=400)
    req_text = " ".join(m.content for m in user_turns[-3:]) + (f" {req.current.name} {req.current.type}" if req.current else "")
    msgs: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT + catalog_prompt(req_text, req.current.model if req.current else None)}]
    for m in req.messages[:-1][-8:]:
        msgs.append({"role": m.role, "content": m.content})
    last = user_turns[-1].content.strip()
    if req.current is not None:
        cur = req.current.model_dump(exclude={"summary"})
        msgs.append({"role": "user", "content": f"CURRENT design:\n{json.dumps(cur)}\n\nChange request: {last}"})
    else:
        msgs.append({"role": "user", "content": last})
    t0 = time.time()
    with _lock:  # one generation at a time on the local model
        raw = call_llm(msgs)
        if str(raw.get("type", "")).lower() == "custom" and not raw.get("parts") and not raw.get("model"):
            raw = ask_for_parts(raw, last)
        try:
            spec, notes = normalize(raw, req.current)
        except (DesignerError, ValidationError, ValueError) as e:
            msgs += [{"role": "assistant", "content": json.dumps(raw)[:4000]},
                     {"role": "user", "content": f"That was not usable ({str(e)[:200]}). Answer again with a valid design."}]
            raw = call_llm(msgs)
            if str(raw.get("type", "")).lower() == "custom" and not raw.get("parts") and not raw.get("model"):
                raw = ask_for_parts(raw, last)
            spec, notes = normalize(raw, req.current)
    for earlier in user_turns[:-1]:  # keep explicit wishes from earlier turns ("round", "3 drawers")
        spec = apply_prompt_hints(spec, earlier.content, notes, sizing=False)
    spec = apply_prompt_hints(spec, last, notes)
    reply = spec.summary or f"Here is your {spec.name.lower()}."
    return {"spec": spec.model_dump(), "reply": reply, "notes": notes, "seconds": round(time.time() - t0, 1),
            "model": active_model()}


# ------------------------------------------------------------------ library

def library_dir():
    d = storage.data_dir() / "library"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_library() -> list[dict]:
    items = []
    for p in library_dir().glob("*.json"):
        data = storage.read_json(p)
        if isinstance(data, dict) and "spec" in data:
            try:
                DesignSpec.model_validate(data["spec"])
            except ValidationError:
                continue
            items.append(data)
    items.sort(key=lambda d: d.get("created", 0), reverse=True)
    return items


def save_to_library(spec: DesignSpec, prompt: str = "") -> dict:
    if len(list(library_dir().glob("*.json"))) >= MAX_LIBRARY:
        raise DesignerError("My designs is full (500). Delete some first.", "library_full", status=400)
    item = {"id": uuid.uuid4().hex[:12], "created": time.time(), "prompt": prompt[:500], "spec": spec.model_dump()}
    storage.atomic_write_json(library_dir() / f"{item['id']}.json", item)
    return item


def delete_from_library(item_id: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{12}", item_id or ""):
        raise DesignerError("Design not found.", "not_found", status=404)
    p = library_dir() / f"{item_id}.json"
    if not p.is_file():
        raise DesignerError("Design not found.", "not_found", status=404)
    p.unlink()


def group_for(spec: DesignSpec) -> str:
    return GROUP_OF.get(spec.type, "furniture")
