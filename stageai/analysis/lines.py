"""Step 3b: find the room's edges and straight lines (wall corners, window and door frames)."""

import cv2
import numpy as np


def canny_edges(bgr: np.ndarray, lo: int = 40, hi: int = 120) -> np.ndarray:
    """All edges. Fixed, fairly low thresholds: real estate photos are bright and
    low-contrast (white walls), and median-based thresholds miss most room edges."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    return cv2.Canny(gray, lo, hi)


def straight_lines(bgr: np.ndarray, min_length_ratio: float = 0.04) -> tuple[np.ndarray, np.ndarray]:
    """Straight line segments via OpenCV's Line Segment Detector (LSD).

    Short segments (texture, noise) are dropped; only lines at least
    `min_length_ratio` of the image diagonal are kept.
    Returns (segments Nx4 as x1,y1,x2,y2 ; white-on-black line image).
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    lsd = cv2.createLineSegmentDetector()
    found = lsd.detect(gray)[0]
    h, w = gray.shape
    canvas = np.zeros((h, w), np.uint8)
    if found is None:
        return np.zeros((0, 4), np.float32), canvas
    segs = found.reshape(-1, 4)
    lengths = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    segs = segs[lengths >= min_length_ratio * np.hypot(h, w)]
    for x1, y1, x2, y2 in segs.astype(int):
        cv2.line(canvas, (x1, y1), (x2, y2), 255, 2, cv2.LINE_AA)
    return segs, canvas
