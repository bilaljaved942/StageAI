"""Style packs + room furniture lists -> prompts for each engine."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

STYLES_DIR = Path(__file__).resolve().parents[1] / "styles"

# What to add per room: (main piece, extras). The main piece goes first in the prompt
# with extra weight, and says WHERE it stands. Without that, SDXL (and especially the fast
# Lightning model, which follows prompts weakly) draws its favourite: a rug and one chair
# in the foreground. Nothing on the ceiling: the ceiling is locked.
ROOM_FURNITURE = {
    "living room": ("a large sofa against the wall",
                    "a coffee table, an area rug, an armchair, a floor lamp, a side table, a potted plant and framed wall art"),
    "bedroom": ("a large double bed with a tall upholstered headboard against the back wall, "
                "with white pillows and a neatly made duvet",
                "two matching nightstands with table lamps on both sides of the bed, an area rug under the bed, "
                "framed art above the headboard"),
    "dining room": ("a long rectangular wooden dining table in the middle of the room with six dining chairs around it",
                    "a large area rug under the table, a vase of flowers on the table, a sideboard against the wall, "
                    "framed wall art"),
    "home office": ("a large wooden writing desk against the wall with an office chair at the desk",
                    "a computer monitor and a desk lamp on the desk, a tall bookshelf filled with books, "
                    "an area rug, a potted plant"),
    # A real kitchen already has its fixtures (protected), so only a light touch.
    "kitchen": ("bar stools",
                "a bowl of fruit, a few cookbooks and a small potted plant on the counter"),
    # A plain room the user calls a kitchen: give it a freestanding island to make sense of it.
    "kitchen (open)": ("a large kitchen island with a stone countertop and a wooden cabinet base, "
                       "with three bar stools along it",
                       "a bowl of fruit on the island, a small potted plant"),
    "bathroom": ("folded towels", "a bath mat, a small plant and a few toiletries"),
}
MAIN_WEIGHT = 1.3  # SDXL prompt emphasis on the main piece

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


def _pieces(room_type: str, has_fixtures: bool = True) -> tuple[str, str]:
    if room_type == "kitchen" and not has_fixtures:
        room_type = "kitchen (open)"
    return ROOM_FURNITURE.get(room_type, ROOM_FURNITURE["living room"])


def furniture_for(room_type: str, has_fixtures: bool = True) -> str:
    main, extras = _pieces(room_type, has_fixtures)
    return f"{main}, {extras}"


def sdxl_prompts(style: StylePack, room_type: str, has_fixtures: bool = True) -> tuple[str, str]:
    """SDXL wants a descriptive tag-style prompt plus a negative prompt.
    The main piece comes first, weighted (ComfyUI's "(text:1.3)" syntax)."""
    main, extras = _pieces(room_type, has_fixtures)
    positive = (
        f"professional real estate photo of a beautifully staged {room_type}, ({main}:{MAIN_WEIGHT}), {extras}, "
        f"{style.description}, colour palette of {', '.join(style.palette)}, "
        "furniture resting on the floor with realistic contact shadows, natural daylight, "
        "photorealistic, sharp focus, interior design magazine"
    )
    negative = f"{BASE_NEGATIVE}, {style.negative_extra}"
    return positive, negative


def gemini_prompt(style: StylePack, room_type: str, has_reference: bool = False, has_fixtures: bool = True) -> str:
    """Nano Banana follows instructions, so we write rules rather than tags."""
    ref = (
        "\nThe second image is an already-staged room from the same home. Match its furniture style, "
        "colours and materials so the listing looks consistent; do not copy its layout."
        if has_reference else ""
    )
    return (
        f"Virtually stage this empty {room_type} for a real estate listing.\n"
        f"Add {furniture_for(room_type, has_fixtures)}.\n"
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
