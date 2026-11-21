"""Pictures that show what each step found."""

import cv2
import numpy as np

from stageai.config import GROUP_COLORS


def overlay_groups(bgr: np.ndarray, groups: dict[str, np.ndarray], alpha: float = 0.5) -> np.ndarray:
    color = np.zeros_like(bgr)
    for name in ["other", "wall", "floor", "fixture", "structure"]:
        color[groups[name]] = GROUP_COLORS[name]
    return cv2.addWeighted(bgr, 1 - alpha, color, alpha, 0)


def overlay_masks(bgr: np.ndarray, paint: np.ndarray, protect: np.ndarray, floor_line: np.ndarray) -> np.ndarray:
    out = bgr.copy()
    tint = out.copy()
    tint[paint] = (80, 200, 80)    # green  = AI may paint here
    tint[protect] = (60, 60, 230)  # red    = locked
    out = cv2.addWeighted(out, 0.45, tint, 0.55, 0)
    pts = [(x, int(y)) for x, y in enumerate(floor_line) if y >= 0]
    for p, q in zip(pts, pts[1:]):
        if q[0] - p[0] == 1:
            cv2.line(out, p, q, (255, 255, 255), 2)
    return out


def _label(img: np.ndarray, text: str) -> np.ndarray:
    img = img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    img = img.copy()
    cv2.rectangle(img, (0, 0), (img.shape[1], 36), (0, 0, 0), -1)
    cv2.putText(img, text, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2, cv2.LINE_AA)
    return img


def make_panel(tiles: list[tuple[str, np.ndarray]], cols: int = 3, tile_w: int = 640) -> np.ndarray:
    """Grid of labelled tiles, for a quick look and for the portfolio."""
    resized = []
    for name, img in tiles:
        h, w = img.shape[:2]
        img = cv2.resize(img, (tile_w, int(h * tile_w / w)), interpolation=cv2.INTER_AREA)
        resized.append(_label(img, name))
    tile_h = max(t.shape[0] for t in resized)
    resized = [cv2.copyMakeBorder(t, 0, tile_h - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in resized]
    while len(resized) % cols:
        resized.append(np.zeros_like(resized[0]))
    rows = [np.hstack(resized[i:i + cols]) for i in range(0, len(resized), cols)]
    return np.vstack(rows)
