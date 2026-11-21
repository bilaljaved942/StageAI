"""Step 7b: quality checks on each generated image.

Structure checks look at the *raw* model output on the locked area. Paste-back
hides changes there, but if the model moved the room (shifted perspective),
the pasted walls won't line up with its furniture. So a raw drift means retry.

  1. ssim         - do the locked areas still look the same?   (texture / brightness)
  2. edge_recall  - are the room's edges still in the same place? (window frames, corners)
  3. depth_diff   - is the 3D shape the same?                    (Depth Anything again)
  4. furniture    - did it actually stage the room?  key item for the room type
                    found by the segmentation model + enough area covered
"""

from dataclasses import asdict, dataclass, field

import cv2
import numpy as np
from PIL import Image

from stageai.analysis import depth as depth_mod
from stageai.analysis import segmentation
from stageai.analysis.lines import canny_edges
from stageai.qc.lock import ssim_map

# Minimum / maximum values to pass. Tuned on the sample rooms; see README.
MIN_SSIM = 0.80
MIN_EDGE_RECALL = 0.75
MAX_DEPTH_DIFF = 0.08
MIN_FURNITURE_SHARE = 0.08   # of the paint area

# What each room type must contain: passes if ANY of these groups is fully found.
# (The segmenter often calls a desk with drawers a "cabinet", so cabinet + chair counts.)
KEY_FURNITURE = {
    "living room": [{"sofa"}, {"armchair"}, {"seat"}],
    "bedroom": [{"bed"}],
    "dining room": [{"table"}, {"coffee table", "chair"}],   # chairs alone are not a dining room
    "home office": [{"desk"}, {"table"}, {"cabinet", "chair"}, {"chest of drawers", "chair"},
                    {"cabinet", "swivel chair"}],            # a chair on a rug is not an office
    "kitchen": [],     # fitted kitchen: light touch, no required item
    "kitchen (open)": [{"kitchen island"}, {"counter"}, {"stool"}],   # plain room called a kitchen
    "bathroom": [],
}
FURNITURE_CLASSES = {
    "bed", "table", "chair", "sofa", "armchair", "seat", "desk", "wardrobe", "lamp", "cushion",
    "chest of drawers", "bookcase", "coffee table", "ottoman", "stool", "swivel chair", "pillow",
    "rug", "plant", "painting", "vase", "shelf", "buffet", "bench", "flower", "basket", "blanket",
    "cabinet", "kitchen island", "counter", "towel", "pot", "flowerpot", "bookshelf",
}


@dataclass
class QCReport:
    ssim: float
    edge_recall: float
    depth_diff: float
    furniture_share: float
    furniture_found: dict[str, float]
    key_item_found: bool
    passed: bool
    reasons: list[str] = field(default_factory=list)
    score: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def run_checks(original: np.ndarray, raw: np.ndarray, final: np.ndarray, paint: np.ndarray,
               original_depth: np.ndarray, furniture: np.ndarray, room_type: str) -> QCReport:
    """original/raw/final: RGB uint8 same size. paint: HxW bool. furniture: HxW bool (from lock)."""
    locked = ~paint

    g_o = cv2.cvtColor(original, cv2.COLOR_RGB2GRAY)
    g_r = cv2.cvtColor(raw, cv2.COLOR_RGB2GRAY)
    ssim = float(ssim_map(g_o, g_r)[locked].mean())

    e_o = (canny_edges(original[..., ::-1]) > 0) & locked
    e_r = cv2.dilate((canny_edges(raw[..., ::-1]) > 0).astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
    edge_recall = float((e_o & e_r).sum() / max(e_o.sum(), 1))

    # Depth Anything gives *relative* depth, re-normalised per image: a sofa near the
    # camera rescales the whole map. So first fit scale + shift on the locked area,
    # then compare.
    d_r = depth_mod.estimate_depth(Image.fromarray(raw))
    x, y = d_r[locked], original_depth[locked]
    scale, shift = np.polyfit(x, y, 1) if x.size > 100 else (1.0, 0.0)
    depth_diff = float(np.abs(scale * x + shift - y).mean())

    furniture_share = float(furniture.sum() / max(paint.sum(), 1))

    labels, id2label = segmentation.segment(Image.fromarray(final))
    found = {}
    for cid, cnt in zip(*np.unique(labels[paint], return_counts=True)):
        name = id2label[int(cid)]
        share = cnt / max(paint.sum(), 1)
        if name in FURNITURE_CLASSES and share >= 0.005:
            found[name] = round(float(share), 3)
    need = KEY_FURNITURE.get(room_type, [])
    key_ok = (not need) or any(group <= found.keys() for group in need)

    reasons = []
    if ssim < MIN_SSIM:
        reasons.append(f"locked area changed look (ssim {ssim:.2f} < {MIN_SSIM})")
    if edge_recall < MIN_EDGE_RECALL:
        reasons.append(f"room edges moved (edge recall {edge_recall:.2f} < {MIN_EDGE_RECALL})")
    if depth_diff > MAX_DEPTH_DIFF:
        reasons.append(f"room shape changed (depth diff {depth_diff:.3f} > {MAX_DEPTH_DIFF})")
    if furniture_share < MIN_FURNITURE_SHARE:
        reasons.append(f"too little furniture ({furniture_share:.0%} of floor area)")
    if not key_ok:
        wanted = " / ".join(" + ".join(sorted(g)) for g in need)
        reasons.append(f"no {wanted} found for a {room_type}")

    # one number to rank attempts: structure first, then staging
    score = (0.35 * ssim + 0.35 * edge_recall + 0.15 * max(0.0, 1 - depth_diff / MAX_DEPTH_DIFF)
             + 0.15 * float(key_ok))
    return QCReport(round(ssim, 3), round(edge_recall, 3), round(depth_diff, 4), round(furniture_share, 3),
                    found, key_ok, not reasons, reasons, round(score, 3))
