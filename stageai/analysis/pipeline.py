"""Runs Steps 1-5 on one photo and saves every result."""

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from stageai.analysis import depth, lines, masks, room_type, segmentation, visualize
from stageai.analysis.image_io import load_image, to_bgr


@dataclass
class RoomAnalysis:
    image: Image.Image
    label_map: np.ndarray
    groups: dict[str, np.ndarray]
    depth: np.ndarray            # HxW float, 1 = near
    canny: np.ndarray            # HxW uint8
    line_image: np.ndarray       # HxW uint8
    paint_mask: np.ndarray       # HxW bool
    protect_mask: np.ndarray     # HxW bool
    room: dict
    report: dict = field(default_factory=dict)


def analyze(path: str | Path) -> RoomAnalysis:
    t = {}
    t0 = time.perf_counter()

    img = load_image(path)                                        # Step 1
    bgr = to_bgr(img)

    s = time.perf_counter()
    label_map, id2label = segmentation.segment(img)               # Step 2
    groups = segmentation.group_masks(label_map, id2label)
    t["segmentation_s"] = time.perf_counter() - s

    s = time.perf_counter()
    depth_map = depth.estimate_depth(img)                         # Step 3a
    t["depth_s"] = time.perf_counter() - s

    s = time.perf_counter()
    canny = lines.canny_edges(bgr)                                # Step 3b
    segs, line_img = lines.straight_lines(bgr)
    t["lines_s"] = time.perf_counter() - s

    s = time.perf_counter()
    room = room_type.suggest_room_type(img, groups)               # Step 4
    t["room_type_s"] = time.perf_counter() - s

    m = masks.build_masks(groups, canny=canny)                    # Step 5

    report = {
        "file": str(path),
        "size": [img.width, img.height],
        "room_type": room,
        "coverage": {k: round(float(v.mean()), 4) for k, v in groups.items()},
        "paint_share": round(float(m["paint"].mean()), 4),
        "protect_share": round(float(m["protect"].mean()), 4),
        "line_segments": int(len(segs)),
        "wall_detail_share": round(float(m["wall_details"].mean()), 4),
        "top_classes": segmentation.class_coverage(label_map, id2label),
        "warnings": _warnings(groups, m),
        "timing_s": {k: round(v, 2) for k, v in {**t, "total_s": time.perf_counter() - t0}.items()},
    }
    a = RoomAnalysis(img, label_map, groups, depth_map, canny, line_img, m["paint"], m["protect"], room, report)
    a.report["_floor_line"] = m["floor_line"]  # kept for the visual, dropped from JSON
    return a


def _warnings(groups: dict[str, np.ndarray], m: dict) -> list[str]:
    w = []
    if groups["floor"].mean() < 0.05:
        w.append("Very little floor found: camera may be pointed too high, or floor is mislabelled.")
    if m["paint"].mean() < 0.05:
        w.append("Paint area is tiny: staging will have little room to add furniture.")
    if groups["other"].mean() > 0.25:
        w.append("Over 25% of pixels are 'other': room may already have furniture or clutter.")
    return w


def save(a: RoomAnalysis, out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bgr = to_bgr(a.image)
    floor_line = a.report.pop("_floor_line")

    seg_overlay = visualize.overlay_groups(bgr, a.groups)
    depth_img = depth.depth_to_image(a.depth)
    depth_color = cv2.applyColorMap(depth_img, cv2.COLORMAP_INFERNO)
    mask_overlay = visualize.overlay_masks(bgr, a.paint_mask, a.protect_mask, floor_line)

    # Control images + masks: these feed the generation step later.
    cv2.imwrite(str(out / "input.png"), bgr)
    cv2.imwrite(str(out / "depth.png"), depth_img)
    cv2.imwrite(str(out / "lines.png"), a.line_image)
    cv2.imwrite(str(out / "canny.png"), a.canny)
    cv2.imwrite(str(out / "paint_mask.png"), a.paint_mask.astype(np.uint8) * 255)
    cv2.imwrite(str(out / "protect_mask.png"), a.protect_mask.astype(np.uint8) * 255)
    np.save(out / "label_map.npy", a.label_map.astype(np.uint8))

    panel = visualize.make_panel([
        ("1. Input", bgr),
        ("2. Segmentation", seg_overlay),
        ("3a. Depth", depth_color),
        ("3b. Lines", a.line_image),
        ("Canny edges", a.canny),
        ("5. Paint (green) / Locked (red)", mask_overlay),
    ])
    cv2.imwrite(str(out / "panel.jpg"), panel, [cv2.IMWRITE_JPEG_QUALITY, 90])

    (out / "analysis.json").write_text(json.dumps(a.report, indent=2))
    return out
