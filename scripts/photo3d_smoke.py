"""Browser check of the "AI room" flow: one photo of an empty room -> textured 3D room.
  python scripts/photo3d_smoke.py --url http://127.0.0.1:5174/ --photo sample_photos/room_70.jpg [--out test-results/photo3d]
Needs the optional models (requirements-photo3d.txt). Writes screenshots and report.json."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:5174/")
    ap.add_argument("--photo", required=True, action="append")
    ap.add_argument("--out", default="test-results/photo3d")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    results, errors = [], []

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": str(detail)})
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome")
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        page = ctx.new_page()
        page.on("dialog", lambda d: d.accept())
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        for photo in a.photo:
            tag = Path(photo).stem
            page.goto(a.url)
            page.evaluate("() => { try { localStorage.clear(); } catch {} }")
            page.reload(); page.wait_for_selector("#emptyState:not([hidden])")
            page.click("[data-start=photo]")
            page.set_input_files("#photoInput", photo)
            page.wait_for_selector("#stageWrap:not([hidden])")
            page.wait_for_timeout(400)
            check(f"{tag}: AI room is the default", page.is_checked("input[name=pmode][value=photo3d]"))
            check(f"{tag}: no corner step needed", page.is_hidden("[data-step=corners]"))
            check(f"{tag}: ready to build", page.inner_text("#validationMsg").strip() == "Ready.", page.inner_text("#validationMsg"))
            page.screenshot(path=str(out / f"{tag}-1-dialog.png"))
            t0 = time.time()
            page.click("#processBtn")
            page.wait_for_function("() => window.__stageai.state.scene && window.__stageai.state.scene.provenance === 'photo-3d'", timeout=300000)
            secs = time.time() - t0
            page.wait_for_timeout(2500)
            s = page.evaluate("() => window.__stageai.state.scene")
            check(f"{tag}: room built", True, f"{secs:.0f}s, {s['room']['width']:.2f} x {s['room']['depth']:.2f} x {s['room']['height']:.2f} m")
            check(f"{tag}: all 4 walls + floor + ceiling textured",
                  s["floor_texture"] and s["ceiling_texture"] and len(s["wall_textures"]) == 4)
            check(f"{tag}: windows/doors detected", len(s.get("openings", [])) > 0, len(s.get("openings", [])))
            check(f"{tag}: photo camera saved", bool(s["camera"].get("photo")))
            page.screenshot(path=str(out / f"{tag}-2-photo-view.png"))
            page.click("[data-view=perspective]"); page.evaluate("() => window.__stageai.viewer.resetCamera()")
            page.wait_for_timeout(800)
            page.screenshot(path=str(out / f"{tag}-3-overview.png"))
            for name in ("Sofa", "Coffee table"):
                page.locator(".lib-card", has_text=name).first.click(); page.wait_for_timeout(500)
            n = page.evaluate("() => window.__stageai.state.scene.objects.length")
            check(f"{tag}: furniture added", n >= 2, n)
            page.evaluate("() => window.__stageai.viewer.photoView(window.__stageai.state.scene.camera.photo)")
            page.wait_for_timeout(800)
            page.screenshot(path=str(out / f"{tag}-4-furnished.png"))
            page.keyboard.press("Control+s"); page.wait_for_timeout(1200)
            with page.expect_download(timeout=60000) as dl:
                page.click("#exportBtn")
            path = out / f"{tag}.glb"
            dl.value.save_as(str(path))
            check(f"{tag}: GLB exported", path.stat().st_size > 50000, f"{path.stat().st_size // 1024} KB")
        check("no JavaScript errors", not errors, errors[:3])
        b.close()
    (out / "report.json").write_text(json.dumps(results, indent=2))
    failed = sum(not r["ok"] for r in results)
    print(f"\n{len(results) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
