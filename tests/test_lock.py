"""Structure lock logic on synthetic images. Segmentation is stubbed so the test
checks the lock rules only (fast, no model download)."""

import numpy as np

from stageai.qc import lock as lock_mod

ID2LABEL = {0: "wall", 1: "floor", 2: "sofa", 3: "ceiling"}


def _scene():
    h, w = 256, 384
    orig = np.full((h, w, 3), 200, np.uint8)
    orig[160:] = (180, 140, 100)                     # floor
    gen = orig.copy()
    gen[:120] = 150                                  # model re-shaded the upper wall (drift)
    gen[160:, :60] = (90, 60, 40)                    # model swapped floor material in a corner (drift)
    gen[180:240, 100:260] = (40, 40, 45)             # a dark "sofa" on the floor
    labels = np.zeros((h, w), np.int32)
    labels[160:] = 1
    labels[180:240, 100:260] = 2
    paint = np.zeros((h, w), bool); paint[150:] = True
    protect = np.zeros((h, w), bool); protect[:60] = True
    floor = np.zeros((h, w), bool); floor[160:] = True
    return orig, gen, labels, paint, protect, floor


def test_lock_keeps_furniture_and_reverts_drift(monkeypatch):
    orig, gen, labels, paint, protect, floor = _scene()
    monkeypatch.setattr(lock_mod.segmentation, "segment", lambda img: (labels, ID2LABEL))
    final, alpha, furn = lock_mod.lock_structure(orig, gen, paint, protect, floor=floor)

    assert (final[:100] == orig[:100]).all()                     # wall drift + protected: original
    assert furn[200:220, 150:220].all()                          # sofa detected
    assert np.abs(final[200:220, 150:220].astype(int) - gen[200:220, 150:220]).max() <= 1  # sofa kept
    assert not furn[200:, :40].any()                             # swapped floor not treated as furniture
    assert np.abs(final[250:, :30].astype(int) - orig[250:, :30]).max() <= 1  # floor material kept


def test_darker_floor_from_model_is_not_a_shadow(monkeypatch):
    """The model repaints the whole floor darker. That must not darken the real floor
    around furniture (it used to leave a dark band around rugs)."""
    orig, gen, labels, paint, protect, floor = _scene()
    gen = orig.copy()
    gen[160:] = (orig[160:] * 0.5).astype(np.uint8)   # whole floor repainted darker
    gen[180:240, 100:260] = (40, 40, 45)              # sofa
    monkeypatch.setattr(lock_mod.segmentation, "segment", lambda img: (labels, ID2LABEL))
    final, _, furn = lock_mod.lock_structure(orig, gen, paint, protect, floor=floor)

    ring = lock_mod._near(furn, 25) & ~lock_mod._near(furn, 8) & floor
    assert final[ring].mean() > 0.9 * orig[ring].mean()
