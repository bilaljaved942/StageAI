"""Step 7a: structure lock.

The model's output is only trusted where it added furniture. Everywhere else we
put the original photo back, so walls, windows, floor texture, radiators and
outlets are pixel-identical to the input.

How we find "where it added furniture":
  1. Segment the generated image (same SegFormer as Step 2). Anything that is not
     room surface (wall / floor / ceiling / window / door / fixture) is furniture or
     decor: sofa, rug, lamp, plant, art... Colour alone fails here: a beige rug on a
     beige floor looks "unchanged", and a re-shaded wall looks "changed".
  2. Backup signals, only where segmentation does not say "wall":
     big colour change (CIELAB) or big texture change (local SSIM; a shaggy rug on
     plank flooring can have the same colour but a different texture).
  3. Near furniture we also keep softer colour changes, so contact shadows survive.
"""

import cv2
import numpy as np
from PIL import Image

from stageai.analysis import segmentation
from stageai.config import STRUCTURE_CLASSES

# Classes that are part of the room itself; everything else in the output is furniture/decor.
# Kitchen/bath fixtures and plants are NOT listed: the room's real ones are already in the
# protect mask, so inside the paint area those labels mean the model ADDED them (a kitchen
# island, a dresser labelled "cabinet", a potted plant, towels) and they must be kept.
DECOR_LOOKALIKES = {"plant"}
ROOM_SURFACE = {"wall", "floor", "ceiling"} | (STRUCTURE_CLASSES - DECOR_LOOKALIKES)
REACH_ABOVE_PAINT_PX = 25  # let tall items (lamp heads, sofa backs) poke slightly above the paint area

STRONG_CHANGE = 14.0   # colour difference that clearly means "new object"
SHADOW_REACH_PX = 40   # how far around furniture soft changes (shadows) are kept
MIN_OBJECT_SHARE = 0.001
TEXTURE_CHANGE_SSIM = 0.35  # local SSIM below this = surface texture clearly replaced


def ssim_map(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Standard SSIM (Gaussian window) on grayscale uint8 images, per pixel."""
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2

    def blur(x):
        return cv2.GaussianBlur(x, (11, 11), 1.5)

    mu_a, mu_b = blur(a), blur(b)
    va, vb, cov = blur(a * a) - mu_a ** 2, blur(b * b) - mu_b ** 2, blur(a * b) - mu_a * mu_b
    return ((2 * mu_a * mu_b + c1) * (2 * cov + c2)) / ((mu_a ** 2 + mu_b ** 2 + c1) * (va + vb + c2))


def color_diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Per-pixel CIELAB distance (roughly 'how different it looks'). Inputs: RGB uint8."""
    la = cv2.cvtColor(cv2.GaussianBlur(a, (5, 5), 0), cv2.COLOR_RGB2LAB).astype(np.float32)
    lb = cv2.cvtColor(cv2.GaussianBlur(b, (5, 5), 0), cv2.COLOR_RGB2LAB).astype(np.float32)
    la[..., 0] *= 100 / 255  # OpenCV scales L to 0..255; bring back to 0..100
    lb[..., 0] *= 100 / 255
    return np.linalg.norm(la - lb, axis=2)


def _near(mask: np.ndarray, px: int) -> np.ndarray:
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1,) * 2)
    return cv2.dilate(mask.astype(np.uint8), k).astype(bool)


def furniture_mask(original: np.ndarray, generated: np.ndarray, paint: np.ndarray,
                   protect: np.ndarray) -> np.ndarray:
    """Solid areas where new things were added (HxW bool)."""
    labels, id2label = segmentation.segment(Image.fromarray(generated))
    ids = lambda names: [i for i, n in id2label.items() if n in names]  # noqa: E731
    semantic = ~np.isin(labels, ids(ROOM_SURFACE))
    is_wall = np.isin(labels, ids({"wall"}))
    is_floor = np.isin(labels, ids({"floor"}))

    # Rugs are flat rectangles (convex in perspective): fill each rug's convex hull,
    # so floor-coloured parts of a rug don't show up as holes.
    rug = np.isin(labels, ids({"rug"})).astype(np.uint8)
    n, comp, stats, _ = cv2.connectedComponentsWithStats(rug, connectivity=8)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= MIN_OBJECT_SHARE * rug.size:
            pts = cv2.findNonZero((comp == i).astype(np.uint8))
            cv2.fillConvexPoly(rug, cv2.convexHull(pts), 1)

    allowed = _near(paint, REACH_ABOVE_PAINT_PX) & ~protect

    # Backup signals catch furniture edges segmentation missed. Never on wall or floor:
    # a re-painted wall or a swapped floor material is drift, not furniture.
    d = color_diff(original, generated)
    tex = ssim_map(cv2.cvtColor(original, cv2.COLOR_RGB2GRAY), cv2.cvtColor(generated, cv2.COLOR_RGB2GRAY))
    tex = cv2.GaussianBlur(tex.astype(np.float32), (0, 0), 4) < TEXTURE_CHANGE_SSIM
    backup = ((d > STRONG_CHANGE) | tex) & ~is_wall & ~is_floor & _near(semantic, 15)

    m = ((semantic | rug.astype(bool) | backup) & allowed).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
    n, comp, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    keep = np.zeros_like(m)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= MIN_OBJECT_SHARE * m.size:
            keep[comp == i] = 1
    # fill holes inside objects (e.g. a sofa cushion close in colour to the floor)
    h, w = keep.shape
    flood = np.pad(keep, 1).copy()
    cv2.floodFill(flood, np.zeros((h + 4, w + 4), np.uint8), (0, 0), 1)
    keep = keep | (flood[1:-1, 1:-1] == 0)
    return keep.astype(bool) & allowed


TONE_SIGMA_PX = 60  # how locally the model's floor tone is measured


def _floor_tone(ratio: np.ndarray, floor: np.ndarray, furn: np.ndarray) -> np.ndarray:
    """Generated/original brightness on open floor (no furniture, no shadows), spread smoothly
    over the whole image. 1.0 means the model kept the floor's brightness."""
    open_floor = floor & ~_near(furn, SHADOW_REACH_PX)
    if open_floor.sum() < 0.002 * floor.size:
        return np.ones_like(ratio)                       # no clean floor to measure: assume unchanged
    m = open_floor.astype(np.float32)
    num = cv2.GaussianBlur(ratio * m, (0, 0), TONE_SIGMA_PX)
    den = cv2.GaussianBlur(m, (0, 0), TONE_SIGMA_PX)
    overall = float(np.median(ratio[open_floor]))
    w = np.clip(den / 0.05, 0, 1)                        # little open floor nearby -> use the overall value
    tone = w * (num / np.maximum(den, 1e-6)) + (1 - w) * overall
    return np.clip(tone, 0.2, 1.5)


def lock_structure(original: np.ndarray, generated: np.ndarray, paint: np.ndarray, protect: np.ndarray,
                   floor: np.ndarray | None = None):
    """Return (final RGB uint8, alpha HxW float, furniture HxW bool).

    final = shadowed_original * (1 - alpha) + generated * alpha
    alpha is 1 on furniture, feathered at the edges, 0 everywhere else.
    Shadows: near furniture, on the ORIGINAL floor, we copy only the brightness drop
    from the model (not its colours), so the floor keeps its real material.
    """
    furn = furniture_mask(original, generated, paint, protect)
    floor = paint if floor is None else floor

    hard = cv2.dilate(furn.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))).astype(np.float32)
    alpha = cv2.GaussianBlur(hard, (0, 0), 2.0)
    alpha[protect] = 0.0
    alpha = np.clip(alpha, 0, 1)

    # shadow transfer: brightness ratio (blurred so textures don't transfer), darkening only
    lum_o = cv2.GaussianBlur(cv2.cvtColor(original, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 4) + 1
    lum_g = cv2.GaussianBlur(cv2.cvtColor(generated, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 4) + 1
    ratio = lum_g / lum_o
    # The model often repaints the whole floor in a different tone (e.g. darker wood).
    # That is not a shadow, so divide out the model's *normal* floor tone, measured on
    # floor a little away from furniture. Only what is darker than that counts as shadow.
    ratio = np.clip(ratio / _floor_tone(ratio, floor & ~protect, furn), 0.45, 1.0)
    zone = (_near(furn, SHADOW_REACH_PX) & floor & ~protect).astype(np.float32)
    zone = cv2.GaussianBlur(zone, (0, 0), 6)
    ratio = 1 - zone * (1 - ratio)
    base = original.astype(np.float32) * ratio[..., None]

    a = alpha[..., None]
    final = base * (1 - a) + generated.astype(np.float32) * a
    return np.clip(final, 0, 255).astype(np.uint8), alpha, furn
