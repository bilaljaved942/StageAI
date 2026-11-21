"""Step 5: build the 'allowed to paint' mask and the 'protected' mask.

paint   = floor + a band of wall just above the floor line
protect = windows, doors, ceiling, fixtures, ... (+ a small safety margin)
paint never overlaps protect.
"""

import cv2
import numpy as np

from stageai.config import PROTECT_MARGIN_PX, WALL_BAND_RATIO


def floor_line(floor: np.ndarray, smooth_px: int = 31) -> np.ndarray:
    """For each column x, the y where the floor starts (topmost floor pixel).

    Columns with no floor get -1. The line is median-smoothed so a few noisy
    pixels don't make it jagged.
    """
    h, w = floor.shape
    has_floor = floor.any(axis=0)
    top = np.where(has_floor, floor.argmax(axis=0), -1).astype(np.int32)
    if has_floor.sum() >= smooth_px:
        # fill gaps from neighbours so the median isn't dragged to -1, then moving median
        xs = np.arange(w)
        filled = np.interp(xs, xs[has_floor], top[has_floor])
        k = smooth_px | 1  # odd window
        padded = np.pad(filled, k // 2, mode="edge")
        smoothed = np.median(np.lib.stride_tricks.sliding_window_view(padded, k), axis=1)
        top = np.where(has_floor, smoothed.astype(np.int32), -1)
    return top


def wall_details(canny: np.ndarray, region: np.ndarray, min_share: float = 0.002) -> np.ndarray:
    """Find fixed objects on the lower wall that furniture must not cover (radiators, vents).

    Only radiator-sized objects (>= min_share of the image) are locked. Small ones
    like outlets are left paintable: locking them punches holes in sofas drawn over
    them, and the lock step restores any outlet that ends up uncovered anyway.

    The segmentation model often calls these "wall". On the photo, though, a bare
    wall has almost no edges, while a radiator or outlet is a *closed outline*.
    So: join nearby edges, fill closed outlines, then remove thin lines (skirting
    boards, wall corners) with an opening. What survives is a solid object.
    """
    edges = (canny > 0) & region
    joined = cv2.dilate(edges.astype(np.uint8), np.ones((5, 5), np.uint8))
    filled = _fill_holes(joined)
    solid = cv2.morphologyEx(filled, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    solid = _drop_small_blobs(solid, min_share=min_share)
    # Skirting boards can form a long, thin closed strip; real fixtures are compact.
    n, labels = cv2.connectedComponents(solid)
    for i in range(1, n):
        pts = np.column_stack(np.nonzero(labels == i)).astype(np.float32)
        (_, _), (a, b), _ = cv2.minAreaRect(pts)
        if max(a, b) > 6 * max(min(a, b), 1):
            solid[labels == i] = 0
    return solid.astype(bool) & region


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    """Fill areas fully enclosed by the mask (flood-fill the background from the border)."""
    h, w = mask.shape
    flood = np.pad(mask, 1).copy()
    cv2.floodFill(flood, np.zeros((h + 4, w + 4), np.uint8), (0, 0), 1)
    holes = flood[1:-1, 1:-1] == 0
    return (mask.astype(bool) | holes).astype(np.uint8)


def build_masks(groups: dict[str, np.ndarray], wall_band_ratio: float = WALL_BAND_RATIO,
                canny: np.ndarray | None = None) -> dict[str, np.ndarray]:
    floor, wall = groups["floor"], groups["wall"]
    h, w = floor.shape

    # 1. Wall band: wall pixels within `band` px above the floor line in the same column.
    top = floor_line(floor)
    band = int(wall_band_ratio * h)
    ys = np.arange(h)[:, None]
    in_band = (top[None, :] >= 0) & (ys >= top[None, :] - band)
    wall_band = wall & in_band

    # 2. Protected: everything that must not change, plus wall details found from edges,
    #    grown by a small margin.
    details = wall_details(canny, wall_band) if canny is not None else np.zeros_like(wall)
    protect = groups["structure"] | groups["fixture"] | details
    if PROTECT_MARGIN_PX > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * PROTECT_MARGIN_PX + 1,) * 2)
        protect = cv2.dilate(protect.astype(np.uint8), k).astype(bool)

    # 3. Paint = floor + wall band, cleaned up (fill small holes, drop specks), minus protected.
    paint = (floor | wall_band).astype(np.uint8)
    paint = cv2.morphologyEx(paint, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    paint = _drop_small_blobs(paint, min_share=0.002)
    paint = paint.astype(bool) & ~protect

    return {"paint": paint, "protect": protect, "wall_band": wall_band, "wall_details": details, "floor_line": top}


def _drop_small_blobs(mask: np.ndarray, min_share: float) -> np.ndarray:
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep = np.zeros_like(mask)
    min_area = min_share * mask.size
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= min_area:
            keep[labels == i] = 1
    return keep
