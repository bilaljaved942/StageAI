"""Browser check of the web demo build (dist/ served like Vercel, rooms in the browser).
  python scripts/build_web.py
  python scripts/web_smoke.py --url http://127.0.0.1:5199/ [--photo sample_photos/room_10.jpg] [--out test-results/web]
Writes screenshots and report.json. Uses a fresh browser profile, so it never touches real visitors' data."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stageai import glb as glbmod  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:5199/")
    ap.add_argument("--photo", default=None)
    ap.add_argument("--out", default="test-results/web")
    ap.add_argument("--skip-ai", action="store_true")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    results, errors = [], []

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": str(detail)})
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)

    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome")
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.goto(a.url)
        page.wait_for_function("() => window.__stageai && navigator.serviceWorker.controller", timeout=30000)
        check("browser storage worker is running", page.evaluate("!!navigator.serviceWorker.controller"))
        page.wait_for_timeout(1500)
        check("web demo note shown", page.locator(".web-note").is_visible())
        check("3D scene import hidden on the web", page.locator('#emptyState [data-start="glb"]').count() == 0)
        cap = page.evaluate("fetch('/api/capabilities').then(r => r.json())")
        check("capabilities say web demo", cap.get("web") and not cap.get("photo3d_available"))
        page.wait_for_selector('.lib-card[data-kind^="model:"]')
        n = page.locator('.lib-card[data-kind^="model:"]').count()
        check("all real 3D models listed", n == 64, f"{n} cards")
        page.screenshot(path=str(out / "01-start.png"))

        # empty room + real models, saved in the browser, survives a reload
        page.click('#emptyState [data-start="blank"]'); page.wait_for_timeout(1000)
        for mid in ["Sofa_01", "coffee_table_round_01", "potted_plant_02"]:
            page.click(f'.lib-card[data-kind="model:{mid}"]'); page.wait_for_timeout(400)
        page.wait_for_function("() => window.__stageai.viewer.objects.size === 3", timeout=30000)
        page.wait_for_timeout(2000)
        real = page.evaluate("[...window.__stageai.viewer.objects.values()].every(e => e.root.getObjectByName('Model'))")
        check("real models drawn", real)
        page.evaluate("window.__stageai.save()"); page.wait_for_selector("#saveState.ok", timeout=10000)
        page.reload()
        page.wait_for_function("() => window.__stageai?.state.scene && window.__stageai.viewer.objects.size === 3", timeout=30000)
        check("room reopens after reload", page.evaluate("window.__stageai.state.scene.objects.length") == 3)
        page.screenshot(path=str(out / "02-room.png"))
        with page.expect_download(timeout=120000) as d:
            page.click("#exportBtn")
        glb_path = out / "room.glb"; d.value.save_as(glb_path)
        rep = glbmod.verify_export(glb_path.read_bytes())
        check("Download 3D works", rep["textures"] >= 3, f"{rep['meshes']} meshes, {rep['textures']} textures")

        # photo -> guided layout, processed in the browser
        if a.photo:
            page.click("#newRoomBtn"); page.click('#newRoomDialog [data-start="photo"]')
            page.set_input_files("#photoInput", a.photo); page.wait_for_timeout(1500)
            ai = page.locator('input[name="pmode"][value="photo3d"]')
            check("AI room disabled on the web", ai.is_disabled(), page.inner_text("#p3dIssues"))
            page.click('.stage-tabs [data-step="corners"]'); page.wait_for_timeout(500)
            page.fill("#photoName", "Web photo room")
            page.click("#processBtn")
            page.wait_for_function("() => !document.getElementById('photoDialog').open", timeout=60000)
            page.wait_for_timeout(2500)
            sc = page.evaluate("window.__stageai.state.scene")
            check("guided photo room built in the browser", sc["provenance"] == "guided-photo-projection" and sc["floor_texture"],
                  f"{sc['floor_texture']} wall {sc['wall_color']}")
            ok = page.evaluate(f"fetch('/api/projects/{page.evaluate('window.__stageai.state.pid')}/assets/{sc['floor_texture']}').then(r => r.ok && r.headers.get('content-type'))")
            check("floor texture stored and served", ok == "image/png", ok)
            page.screenshot(path=str(out / "03-photo-room.png"))

        rooms = page.evaluate("fetch('/api/projects').then(r => r.json())")["projects"]
        check("My rooms lists the rooms", len(rooms) == (2 if a.photo else 1), [r["name"] for r in rooms])

        # AI designer through the server function
        if not a.skip_ai:
            st = page.evaluate("fetch('/api/designer/status').then(r => r.json())")
            check("AI designer function answers", "available" in st, st.get("message"))
            if st.get("available"):
                page.click("#designBtn"); page.wait_for_selector("#chatExamples button")
                page.fill("#chatInput", "a grey sofa"); page.click("#chatSend")
                page.wait_for_function("() => !document.getElementById('pvAdd').disabled", timeout=90000)
                page.wait_for_timeout(1500)
                check("AI designer works on the web", "Sorry" not in page.locator(".msg.bot").last.inner_text(), page.inner_text("#pvSize"))
                page.locator(".preview").screenshot(path=str(out / "04-designer.png"))
                page.click("#pvSave"); page.wait_for_timeout(800)
                lib = page.evaluate("fetch('/api/library').then(r => r.json())")["items"]
                check("design saved in the browser", len(lib) == 1)
                page.keyboard.press("Escape")
                page.evaluate(f"fetch('/api/library/{lib[0]['id']}', {{method: 'DELETE'}})")
                page.wait_for_timeout(300)
                check("design deleted", page.evaluate("fetch('/api/library').then(r => r.json())")["items"] == [])

        for r in rooms:
            page.evaluate(f"fetch('/api/projects/{r['id']}', {{method: 'DELETE'}})")
        page.wait_for_timeout(300)
        check("rooms deleted", page.evaluate("fetch('/api/projects').then(r => r.json())")["projects"] == [])
        bad = [e for e in errors if "favicon" not in e]
        check("no JavaScript errors", not bad, "; ".join(bad[:3]))
        b.close()
    (out / "report.json").write_text(json.dumps(results, indent=1))
    fails = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(fails)} passed, {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
