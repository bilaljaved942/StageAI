"""Step 1: load and resize the photo."""

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from stageai.config import MAX_SIDE


def load_image(path: str | Path, max_side: int = MAX_SIDE) -> Image.Image:
    """Load an image, fix phone rotation (EXIF), convert to RGB, and resize.

    Sides are rounded to multiples of 8 because SDXL needs that later.
    """
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    w, h = img.size
    scale = min(1.0, max_side / max(w, h))
    new_w = max(8, int(round(w * scale / 8)) * 8)
    new_h = max(8, int(round(h * scale / 8)) * 8)
    if (new_w, new_h) != (w, h):
        img = img.resize((new_w, new_h), Image.LANCZOS)
    return img


def to_bgr(img: Image.Image) -> np.ndarray:
    """PIL RGB -> OpenCV BGR array."""
    return np.array(img)[:, :, ::-1].copy()
