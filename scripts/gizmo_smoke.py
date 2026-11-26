"""Drag the real TransformControls handles with the mouse.

  python scripts/gizmo_smoke.py --url http://127.0.0.1:5180/ [--out test-results/gizmo]

Creates a blank room, adds a coffee table, then uses actual pointer events on
the translate X arrow, the rotate Y ring and the scale X handle, and checks
that the saved object state changed accordingly (with snapping and clamping).
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]

HANDLE_JS = """([mode, axis]) => {
  const v = window.__stageai.viewer, tc = v.tc;
  v.scene.updateMatrixWorld(true);
  tc.updateMatrixWorld(true);
  const V = v.camera.position.constructor;
  const cam = v.camera, rect = v.renderer.domElement.getBoundingClientRect();
  const toScreen = (p) => { const q = p.clone().project(cam); return [rect.left + (q.x + 1) / 2 * rect.width, rect.top + (1 - q.y) / 2 * rect.height]; };
  const o = tc.object.getWorldPosition(new V());
  const h = tc._gizmo.picker[mode].children.find(c => c.name === axis);
  h.updateMatrixWorld(true);
  const s = new V().setFromMatrixScale(h.matrixWorld).x;
  const unit = new V(axis === 'X' ? 1 : 0, axis === 'Y' ? 1 : 0, axis === 'Z' ? 1 : 0);
  let at;
  if (mode === 'rotate') {
    // a point on the Y ring's centre line (radius 0.5), on the camera's right side
    const right = new V(1, 0, 0).applyQuaternion(cam.quaternion); right.y = 0; right.normalize();
    at = o.clone().addScaledVector(right, 0.5 * s);
  } else {
    // middle of the arrow / scale stick, on whichever side the gizmo shows it
    const box = new (v.selBox.box.constructor)().setFromObject(h);
    at = box.getCenter(new V());
  }
  const a = toScreen(o), b = toScreen(o.clone().add(unit));
  return { at: toScreen(at), origin: a, axisDir: [b[0] - a[0], b[1] - a[1]] };
}"""


def launch_browser(p, headless=True):
    """Use the installed Chrome, else Edge; never download a browser."""
    for channel in ("chrome", "msedge"):
        try:
            return p.chromium.launch(channel=channel, headless=headless)
        except Exception as e:  # channel not installed
            last = e
    raise SystemExit(f"Install Google Chrome or Microsoft Edge for browser tests ({last})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:5174/")
    ap.add_argument("--out", default=str(ROOT / "test-results" / "gizmo"))
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    results = []

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)

    with sync_playwright() as p:
        browser = launch_browser(p, headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 920})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(a.url)
        page.evaluate("() => { try { localStorage.clear(); } catch {} }")
        page.reload()
        page.click("[data-start=blank]")
        page.wait_for_function("() => window.__stageai.state.scene && window.__stageai.state.scene.provenance === 'manual'")
        page.click('.lib-card[data-kind="coffee_table"]')
        page.wait_for_timeout(600)
        obj = lambda: page.evaluate("window.__stageai.state.scene.objects[0]")  # noqa: E731
        start = obj()

        def drag(mode, axis, dx, dy):
            page.click(f"[data-gizmo={mode}]")
            page.wait_for_timeout(250)
            h = page.evaluate(HANDLE_JS, [mode, axis])
            x, y = h["at"]
            page.mouse.move(x, y)
            page.wait_for_timeout(120)
            page.mouse.down()
            if mode in ("translate", "scale"):  # along the projected +axis direction
                vx, vy = h["axisDir"]
                n = max((vx * vx + vy * vy) ** 0.5, 1e-6)
                dx, dy = vx / n * dx, vy / n * dx
            for i in range(1, 13):
                page.mouse.move(x + dx * i / 12, y + dy * i / 12)
                page.wait_for_timeout(16)
            page.mouse.up()
            page.wait_for_timeout(300)

        drag("translate", "X", 60, 0)
        moved = obj()
        check("translate arrow drag moves along X", moved["position"][0] > start["position"][0] + 0.15,
              f"x {start['position'][0]} -> {moved['position'][0]}")
        check("translate keeps Z and floor contact", abs(moved["position"][2] - start["position"][2]) < 1e-6
              and moved["position"][1] == 0)
        check("translate snaps to 10 cm", abs(round(moved["position"][0] / 0.1) * 0.1 - moved["position"][0]) < 1e-3,
              str(moved["position"][0]))
        page.screenshot(path=str(out / "gizmo-translate.png"))
        drag("translate", "X", 2000, 0)  # far beyond the wall
        far = obj()
        check("drag is clamped by the wall (rotated footprint)", far["position"][0] <= 2.5 - far["dimensions"][0] / 2 + 1e-6,
              str(far["position"][0]))
        n_hist = page.evaluate("window.__stageai.state.history.length")
        drag("rotate", "Y", 0, 90)
        rot = obj()
        check("rotate ring drag changes Y rotation", abs(rot["rotation"]) > 1, f"{rot['rotation']} deg")
        check("rotation snaps to 15 degrees", abs(round(rot["rotation"] / 15) * 15 - rot["rotation"]) < 0.05)
        page.screenshot(path=str(out / "gizmo-rotate.png"))
        drag("scale", "X", 80, 0)
        sc = obj()
        check("scale handle drag resizes the object", abs(sc["dimensions"][0] - rot["dimensions"][0]) > 0.02,
              f"{rot['dimensions'][0]} -> {sc['dimensions'][0]}")
        check("scale leaves height unchanged", abs(sc["dimensions"][1] - rot["dimensions"][1]) < 1e-6)
        check("each drag is one undo step", page.evaluate("window.__stageai.state.history.length") == n_hist + 2)
        page.keyboard.press("Control+z"); page.wait_for_timeout(200)
        check("undo restores size after drag", abs(obj()["dimensions"][0] - rot["dimensions"][0]) < 1e-6)
        page.screenshot(path=str(out / "gizmo-scale.png"))
        check("no JavaScript errors", not errors, " | ".join(errors[:3]))
        browser.close()
    rep = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "passed": sum(r["ok"] for r in results),
           "failed": sum(not r["ok"] for r in results), "results": results}
    (out / "report.json").write_text(json.dumps(rep, indent=2))
    print(f"\n{rep['passed']} passed, {rep['failed']} failed")
    return 0 if rep["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
