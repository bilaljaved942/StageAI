"""Mask rules tested on a fake room, no models needed."""

import numpy as np

from stageai.analysis.masks import build_masks, floor_line


def fake_room(h=200, w=300):
    """Top 20%: ceiling. Middle: wall with a window. Bottom 40%: floor."""
    z = np.zeros((h, w), bool)
    ceiling, wall, floor, window = z.copy(), z.copy(), z.copy(), z.copy()
    ceiling[:40] = True
    wall[40:120] = True
    floor[120:] = True
    window[50:100, 200:260] = True
    wall &= ~window
    return {
        "floor": floor, "wall": wall, "structure": ceiling | window,
        "fixture": z.copy(), "kitchen_fixture": z.copy(), "bathroom_fixture": z.copy(),
        "other": z.copy(),
    }


def test_floor_line_finds_floor_top():
    g = fake_room()
    top = floor_line(g["floor"])
    assert (top == 120).all()


def test_paint_covers_floor_and_lower_wall_only():
    g = fake_room()
    m = build_masks(g, wall_band_ratio=0.2)  # band = 40px above floor -> y 80..119
    paint = m["paint"]
    assert paint[150:, :].all()            # floor is paintable
    assert paint[90:120, :150].all()       # lower wall is paintable
    assert not paint[:79, :].any()         # upper wall + ceiling are not


def test_paint_never_touches_protected():
    g = fake_room()
    m = build_masks(g, wall_band_ratio=0.5)  # band reaches the window
    assert not (m["paint"] & m["protect"]).any()
    assert not m["paint"][50:100, 200:260].any()  # window untouched


def test_radiator_outline_is_protected_but_skirting_line_is_not():
    import cv2
    g = fake_room()
    canny = np.zeros((200, 300), np.uint8)
    cv2.rectangle(canny, (30, 95), (90, 115), 255, 1)   # radiator outline on the lower wall
    cv2.line(canny, (0, 118), (299, 118), 255, 1)       # skirting board: a line, not a shape
    m = build_masks(g, wall_band_ratio=0.25, canny=canny)
    assert m["wall_details"][100:110, 40:80].all()      # radiator locked
    assert not m["paint"][100:110, 40:80].any()
    assert m["paint"][100:110, 110:185].all()           # plain wall (away from the window) still paintable
