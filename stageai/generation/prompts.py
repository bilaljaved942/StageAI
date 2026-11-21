"""Style packs + room furniture lists -> prompts for each engine."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

STYLES_DIR = Path(__file__).resolve().parents[1] / "styles"

# What to add per room. Nothing on the ceiling: the ceiling is locked.
ROOM_FURNITURE = {
    "living room": "a large sofa against the wall, a coffee table, an area rug, an armchair, a floor lamp, a side table, a potted plant and framed wall art",
    "bedroom": "a bed with a headboard and bedding, two nightstands with table lamps, an area rug, a dresser and framed wall art",
    "dining room": "a dining table with chairs, an area rug, a sideboard, a vase and framed wall art",
    "home office": "a desk, an office chair, a bookshelf, a desk lamp, an area rug and a potted plant",
    # Kitchens and bathrooms already have fixtures: light touch only.
    "kitchen": "bar stools, a bowl of fruit, a few cookbooks and a small potted plant on the counter",
    "bathroom": "folded towels, a bath mat, a small plant and a few toiletries",
}

BASE_NEGATIVE = (
    "people, text, watermark, logo, blurry, lowres, distorted, deformed furniture, floating furniture, "
    "furniture blocking windows, extra windows, extra doors, ceiling lamp, cartoon, illustration, painting, cgi, 3d render"
)


@dataclass(frozen=True)
class StylePack:
    key: str
    name: str
    description: str
    palette: tuple[str, ...]
    negative_extra: str
    lora: dict | None


@lru_cache
def load_style(key: str) -> StylePack:
    path = STYLES_DIR / f"{key.lower()}.yaml"
    if not path.exists():
        raise ValueError(f"Unknown style '{key}'. Available: {available_styles()}")
    d = yaml.safe_load(path.read_text())
    return StylePack(key.lower(), d["name"], " ".join(d["description"].split()),
                     tuple(d.get("palette", [])), d.get("negative_extra", ""), d.get("lora"))


def available_styles() -> list[str]:
    return sorted(p.stem for p in STYLES_DIR.glob("*.yaml"))


def furniture_for(room_type: str) -> str:
    return ROOM_FURNITURE.get(room_type, ROOM_FURNITURE["living room"])


def sdxl_prompts(style: StylePack, room_type: str) -> tuple[str, str]:
    """SDXL wants a descriptive tag-style prompt plus a negative prompt."""
    positive = (
        f"professional real estate photo of a beautifully staged {room_type}, {furniture_for(room_type)}, "
        f"{style.description}, colour palette of {', '.join(style.palette)}, "
        "furniture resting on the floor with realistic contact shadows, natural daylight, "
        "photorealistic, sharp focus, interior design magazine"
    )
    negative = f"{BASE_NEGATIVE}, {style.negative_extra}"
    return positive, negative


def gemini_prompt(style: StylePack, room_type: str, has_reference: bool = False) -> str:
    """Nano Banana follows instructions, so we write rules rather than tags."""
    ref = (
        "\nThe second image is an already-staged room from the same home. Match its furniture style, "
        "colours and materials so the listing looks consistent; do not copy its layout."
        if has_reference else ""
    )
    return (
        f"Virtually stage this empty {room_type} for a real estate listing.\n"
        f"Add {furniture_for(room_type)}.\n"
        f"Style: {style.description}. Colour palette: {', '.join(style.palette)}.\n"
        "Strict rules:\n"
        "- Keep the exact same camera angle, framing, crop and perspective.\n"
        "- Do not change the walls, wall colour, windows, the view through the windows, doors, ceiling, "
        "ceiling fixtures, floor material, skirting boards, outlets or radiators.\n"
        "- Only add furniture and decor that stands on the floor or hangs on the walls. Do not block windows or doors.\n"
        "- Furniture must sit on the floor with correct perspective, scale and soft contact shadows.\n"
        "- Photorealistic, natural light, professional real estate photography. No text or watermarks."
        f"{ref}"
    )
