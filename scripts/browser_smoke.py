"""End-to-end browser acceptance run against a live StageAI server.

  python scripts/browser_smoke.py --url http://127.0.0.1:5180/ [--out test-results/browser]

Uses the installed Chrome (Playwright channel "chrome") instead of downloading
a browser. Covers: guided processing of a real room photo, furniture add,
click-select, numeric edits, rotation, resize, duplicate, delete, undo/redo,
room clamping, views/visibility, save + reload with camera state, original
photo reopen, export + independent reopen, WorldBuilder GLB import, and
console errors. Writes screenshots and report.json.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from playwright.sync_api import Page, sync_playwright  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "worldbuilder-demo"


class Run:
    def __init__(self, page: Page, out: Path):
        self.page, self.out = page, out
        self.results: list[dict] = []
        self.console: list[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append({"name": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)

    def shot(self, name: str) -> None:
        self.page.screenshot(path=str(self.out / f"{name}.png"))

    def js(self, expr: str):
        return self.page.evaluate(expr)

    def objects(self):
        return self.js("window.__stageai.state.scene ? window.__stageai.state.scene.objects : []")

    def wait_idle(self, ms: int = 400) -> None:
        self.page.wait_for_timeout(ms)


def screen_of(run: Run, world: list[float]) -> tuple[float, float]:
    return tuple(run.page.evaluate("""(p) => {
      const v = window.__stageai.viewer, c = v.renderer.domElement.getBoundingClientRect();
      const THREE_V = v.camera.position.clone().set(p[0], p[1], p[2]).project(v.camera);
      return [c.left + (THREE_V.x + 1) / 2 * c.width, c.top + (1 - THREE_V.y) / 2 * c.height];
    }""", world))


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
    ap.add_argument("--out", default=str(ROOT / "test-results" / "browser"))
    ap.add_argument("--headed", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    photo = FIX / "living-room-photo.jpg"
    glb_path = FIX / "scene_lite.glb"
    if not photo.exists() or not glb_path.exists():
        print("Run scripts/fetch_test_scene.py first.")
        return 2
    scale = json.loads((FIX / "layout.json").read_text())["estimated_metric_scale"]

    with sync_playwright() as p:
        browser = launch_browser(p, headless=not a.headed)
        ctx = browser.new_context(viewport={"width": 1500, "height": 920}, accept_downloads=True)
        page = ctx.new_page()
        run = Run(page, out)
        page.on("console", lambda m: run.console.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: run.console.append(f"pageerror: {e}"))
        page.on("dialog", lambda d: d.accept())
        try:
            page.goto(a.url)
            page.evaluate("() => { try { localStorage.clear(); } catch {} }")
            page.reload()
            page.wait_for_selector("#emptyState:not([hidden])")
            run.shot("01-empty-state")
            run.check("empty state shown", page.is_visible("#emptyState"))
            run.check("library has 14 assets", page.locator(".lib-card:not(:has(.badge))").count() == 14)  # saved AI designs carry a badge

            # ---- guided photo workflow -------------------------------------
            page.click("[data-start=photo]")
            page.set_input_files("#photoInput", str(photo))
            page.wait_for_selector("#stageWrap:not([hidden])")
            page.wait_for_timeout(500)
            run.shot("02-photo-crop")
            page.check("input[name=pmode][value=guided]")  # the AI room is the default when installed
            page.click("[data-step=corners]")
            page.wait_for_selector(".corner")
            # drag corner 1 (back-left) a little with the real pointer
            page.wait_for_timeout(400)  # let the stage finish redrawing
            box = None
            for _ in range(10):  # the SVG is rebuilt on resize; retry if the node was replaced
                box = page.locator('.corner[data-h="c0"] .corner-dot').bounding_box()
                if box:
                    break
                page.wait_for_timeout(150)
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx - 30, cy + 10, steps=6); page.mouse.up()
            run.check("floor outline valid", page.inner_text("#validationMsg").strip() == "Ready.",
                      page.inner_text("#validationMsg"))
            page.fill("#roomW", "5.2"); page.fill("#roomD", "4.4"); page.fill("#roomH", "2.6")
            page.check("#roomMeasured")
            run.check("AI mode disabled on unsupported hardware",
                      page.is_disabled('input[name=pmode][value=worldbuilder]'))
            run.shot("03-photo-corners")
            page.click("#processBtn")
            page.wait_for_function("() => window.__stageai.state.scene && window.__stageai.state.scene.provenance === 'guided-photo-projection'", timeout=60000)
            page.wait_for_timeout(1200)
            scene = run.js("window.__stageai.state.scene")
            run.check("guided room created", scene["shell"] and scene["floor_texture"] and scene["floor_texture"].startswith("floor-"))
            run.check("no invented detections", len(scene["objects"]) == 0, f"{len(scene['objects'])} objects")
            run.check("measured dimensions kept", scene["room"] == {"width": 5.2, "depth": 4.4, "height": 2.6, "source": "user-measured"})
            run.check("guided notes present", any("approximation" in w for w in scene["warnings"]))
            shell = run.js("window.__stageai.viewer.shell.children[0].children.map(m => m.name)")
            run.check("real floor/wall/ceiling meshes", set(shell) >= {"Floor", "Wall back", "Wall front", "Wall left", "Wall right", "Ceiling"}, ",".join(shell))
            run.shot("04-guided-room")

            # ---- furniture ---------------------------------------------------
            page.click('.lib-card[data-kind="sofa"]')
            page.click('.lib-card[data-kind="coffee_table"]')
            page.click('.lib-card[data-kind="floor_lamp"]')
            page.wait_for_timeout(500)
            objs = run.objects()
            run.check("three assets added", [o["kind"] for o in objs] == ["sofa", "coffee_table", "floor_lamp"])
            sofa = objs[0]
            # numeric move of the sofa to the back wall
            page.evaluate("id => window.__stageai.select(id)", sofa["id"])
            run.check("selection bar and details appear", page.is_visible("#selBar") and page.is_visible("#propsCard"))
            page.click("#posDetails > summary")
            page.fill("#pZ", "-1.6"); page.press("#pZ", "Enter"); page.wait_for_timeout(200)
            sofa = run.objects()[0]
            run.check("numeric Z applied with room clamp", abs(sofa["position"][2] - (-4.4 / 2 + 0.92 / 2)) < 1e-3 or abs(sofa["position"][2] + 1.6) < 1e-3,
                      str(sofa["position"]))
            page.fill("#pX", "99"); page.press("#pX", "Enter"); page.wait_for_timeout(200)
            sofa = run.objects()[0]
            run.check("clamped inside room on X", abs(sofa["position"][0] - (5.2 / 2 - 2.1 / 2)) < 1e-3, str(sofa["position"]))
            page.fill("#pX", "0"); page.press("#pX", "Enter")
            page.fill("#pRotN", "90"); page.press("#pRotN", "Enter"); page.wait_for_timeout(200)
            run.check("rotation applied", abs(run.objects()[0]["rotation"] - 90) < 1e-6)
            page.fill("#pRotN", "0"); page.press("#pRotN", "Enter")
            page.fill("#pW", "2.4"); page.press("#pW", "Enter"); page.wait_for_timeout(200)
            run.check("resize applied", abs(run.objects()[0]["dimensions"][0] - 2.4) < 1e-6)
            page.fill("#pName", "Main sofa"); page.press("#pName", "Enter")
            run.check("rename applied", run.objects()[0]["name"] == "Main sofa")

            # click selection on the canvas (deselect first)
            page.keyboard.press("Escape")
            table = run.objects()[1]
            x, y = screen_of(run, [table["position"][0], table["dimensions"][1] - 0.01, table["position"][2]])
            page.mouse.click(x, y)
            page.wait_for_timeout(200)
            run.check("click selects object in 3D", run.js("window.__stageai.state.selected") == table["id"])

            # duplicate / delete / undo / redo via keyboard
            n0 = len(run.objects())
            page.locator("canvas.viewport-canvas").focus()
            page.keyboard.press("Control+d"); page.wait_for_timeout(150)
            run.check("duplicate (Ctrl+D)", len(run.objects()) == n0 + 1)
            page.keyboard.press("Delete"); page.wait_for_timeout(150)
            run.check("delete (Del)", len(run.objects()) == n0)
            page.keyboard.press("Control+z"); page.wait_for_timeout(150)
            run.check("undo (Ctrl+Z)", len(run.objects()) == n0 + 1)
            page.keyboard.press("Control+y"); page.wait_for_timeout(150)
            run.check("redo (Ctrl+Y)", len(run.objects()) == n0)

            # oversize object warning instead of distortion
            page.click('.lib-card[data-kind="wardrobe"]'); page.wait_for_timeout(150)
            page.fill("#pW", "9"); page.press("#pW", "Enter"); page.wait_for_timeout(150)
            ward = run.objects()[-1]
            run.check("oversized object kept its size and warns", abs(ward["dimensions"][0] - 9) < 1e-6 and page.is_visible("#pWarn"))
            page.keyboard.press("Escape")
            page.locator("canvas.viewport-canvas").focus()
            page.evaluate("id => window.__stageai.select(id)", ward["id"])
            page.click("#delBtn")

            # ---- views & visibility -----------------------------------------
            page.click("[data-view=top]"); page.wait_for_timeout(400); run.shot("05-top-view")
            run.check("top view uses orthographic camera", run.js("window.__stageai.viewer.camera.isOrthographicCamera") is True)
            z0 = run.js("window.__stageai.viewer.ortho.zoom")
            page.click("#zoomInBtn"); page.wait_for_timeout(400)
            z1 = run.js("window.__stageai.viewer.ortho.zoom")
            run.check("zoom-in button zooms the top view", z1 > z0 * 1.2, f"{z0:.2f}->{z1:.2f}")
            page.click("[data-view=perspective]"); page.wait_for_timeout(300)
            dist = "window.__stageai.viewer.persp.position.distanceTo(window.__stageai.viewer.orbit.target)"
            d0 = run.js(dist)
            page.click("#zoomOutBtn"); page.wait_for_timeout(400)
            d1 = run.js(dist)
            page.locator("canvas.viewport-canvas").focus(); page.keyboard.press("+"); page.wait_for_timeout(400)
            d2 = run.js(dist)
            run.check("zoom-out button and + key zoom the 3D view", d1 > d0 * 1.2 and d2 < d1 * 0.85, f"{d0:.2f}->{d1:.2f}->{d2:.2f}")
            page.click("[data-view=walk]"); page.wait_for_timeout(300)
            z0 = run.js("window.__stageai.viewer.camera.position.z")
            page.keyboard.down("w"); page.wait_for_timeout(700); page.keyboard.up("w")
            z1 = run.js("window.__stageai.viewer.camera.position.z")
            run.check("walk mode WASD moves camera", z1 < z0 - 0.3, f"{z0:.2f}->{z1:.2f}")
            y0 = run.js("window.__stageai.viewer.walk.yaw")
            page.keyboard.down("ArrowLeft"); page.wait_for_timeout(400); page.keyboard.up("ArrowLeft")
            y1 = run.js("window.__stageai.viewer.walk.yaw")
            box = page.locator("canvas.viewport-canvas").bounding_box()
            mx, my = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(mx, my); page.mouse.down(); page.mouse.move(mx + 150, my, steps=8); page.mouse.up()
            y2 = run.js("window.__stageai.viewer.walk.yaw")
            run.check("walk mode turns with arrow keys and left-drag", y1 > y0 + 0.3 and y2 < y1 - 0.3, f"{y0:.2f}->{y1:.2f}->{y2:.2f}")
            run.shot("06-walk")
            page.keyboard.press("Escape"); page.wait_for_timeout(200)
            run.check("Esc exits walk", run.js("window.__stageai.viewer.mode") == "perspective")
            page.click("#viewMenuBtn")
            page.click("#wireBtn"); page.wait_for_timeout(200); run.shot("07-wireframe"); page.click("#wireBtn")
            page.click("label.switch:has(#vWalls)"); page.wait_for_timeout(200)
            walls_hidden = run.js("window.__stageai.viewer.shell.children[0].children.filter(m=>m.name.startsWith('Wall')).every(m=>!m.visible)")
            run.check("walls visibility switch", walls_hidden)
            page.click("label.switch:has(#vWalls)")
            page.click("#resetCamBtn")
            run.check("view menu closes after reset", not page.is_visible("#viewMenu"))

            # ---- save + reload ----------------------------------------------
            page.evaluate("() => { const v = window.__stageai.viewer; v.persp.position.set(3.1, 2.2, 3.3); v.orbit.target.set(0.2, 0.5, -0.4); v.orbit.update(); }")
            page.keyboard.press("Control+s")
            page.wait_for_selector("#saveState.ok")
            saved_names = [o["name"] for o in run.objects()]
            cam = run.js("window.__stageai.state.scene.camera")
            page.reload()
            page.wait_for_function("() => window.__stageai.state.scene && window.__stageai.state.scene.objects.length > 0", timeout=30000)
            page.wait_for_timeout(800)
            run.check("objects persist after reload", [o["name"] for o in run.objects()] == saved_names)
            cam2 = run.js("window.__stageai.viewer.getCameraState()")
            run.check("camera state restored", all(abs(a1 - b1) < 0.05 for a1, b1 in zip(cam["position"], cam2["position"])),
                      f"{cam['position']} vs {cam2['position']}")
            run.check("reprocess original available", page.is_visible("#reprocessBtn"))
            page.click("#reprocessBtn")
            page.wait_for_selector("#stageWrap:not([hidden])", timeout=10000)
            page.wait_for_timeout(400)
            run.check("original photo reopened with saved corners", run.js("document.querySelectorAll('.corner').length") == 4)
            run.shot("08-reprocess")
            page.click("#cancelPhotoBtn")

            # ---- export -------------------------------------------------------
            with page.expect_download(timeout=60000) as dl:
                page.click("#exportBtn")
            path = out / "export-guided.glb"
            dl.value.save_as(str(path))
            run.check("GLB downloaded", path.stat().st_size > 1000, f"{path.stat().st_size} bytes")
            from stageai import glb as glbmod
            rep = glbmod.verify_export(path.read_bytes())
            names = rep["node_names"]
            run.check("export has named objects", "Main sofa" in names and "Floor" in names and "Wall back" in names, ",".join(names[:12]))
            run.check("export embeds floor texture", rep["textures"] >= 1, str(rep["textures"]))
            run.check("export is metric", 4.5 < max(rep["extent_m"]) < 6.5, str(rep["extent_m"]))
            run.check("no editor helpers in export", not any(n in names for n in ("EditorGrid", "SelectionBox", "TransformGizmo")))

            # ---- AI furniture designer (real local model) -------------------
            status = page.evaluate("fetch('/api/designer/status').then(r => r.json())")
            if not status.get("available"):
                run.check("AI designer (skipped: local model not available)", True, status.get("message", ""))
            else:
                page.click("#designBtn")
                page.wait_for_selector("#chatExamples button")
                run.shot("08b-designer-open")
                page.fill("#chatInput", "a round oak dining table for 4")
                page.click("#chatSend")
                page.wait_for_function("() => !document.getElementById('pvAdd').disabled", timeout=240000)
                spec = page.evaluate("window.__stageai_designer_spec = null") or None
                info = page.inner_text("#pvName")
                run.shot("08c-designer-result")
                bot = page.locator(".msg.bot").last.inner_text()
                run.check("AI designer answers and shows a 3D preview", bool(info) and "Sorry" not in bot, f"{info} | {bot[:80]}")
                page.fill("#chatInput", "make it darker")
                page.click("#chatSend")
                page.wait_for_function("() => document.querySelectorAll('.msg.bot').length >= 3 && !document.getElementById('chatSend').disabled", timeout=240000)
                run.check("AI designer handles a follow-up change", "Sorry" not in page.locator(".msg.bot").last.inner_text(),
                          page.locator(".msg.bot").last.inner_text()[:80])
                page.click("#pvSave"); page.wait_for_timeout(800)
                run.check("design saved to My designs", page.locator('.lib-card .badge').count() >= 1)
                n0 = len(run.objects())
                page.click("#pvAdd"); page.wait_for_timeout(800)
                objs = run.objects()
                run.check("design added to the room", len(objs) == n0 + 1 and (objs[-1].get("design") or objs[-1].get("model")),
                          objs[-1].get("name", ""))
                run.shot("08d-design-in-room")
                page.keyboard.press("Control+s"); page.wait_for_selector("#saveState.ok")

            # ---- WorldBuilder GLB import --------------------------------------
            page.click("#newRoomBtn")
            page.click("#newRoomDialog [data-start=glb]")
            page.set_input_files("#glbInput", str(glb_path))
            page.fill("#glbScale", str(scale))
            page.fill("#glbName", "WorldBuilder demo living room")
            page.click("#glbImportBtn")
            page.wait_for_function("() => window.__stageai.state.scene && window.__stageai.state.scene.provenance === 'imported-glb'", timeout=120000)
            page.wait_for_timeout(2500)
            objs = run.objects()
            rendered = run.js("[...window.__stageai.viewer.objects.values()].filter(e => e.root.children[0] && e.root.children[0].name === 'Mesh').length")
            run.check("imported meshes are independent objects", len(objs) == 43 and rendered == 43, f"{len(objs)} objs, {rendered} rendered")
            textured = run.js("(() => { let n = 0; window.__stageai.viewer.objectsRoot.traverse(o => { if (o.isMesh && o.material.map && o.material.map.image) n++; }); return n; })()")
            run.check("imported textures render", textured >= 40, f"{textured} textured meshes")
            room = run.js("window.__stageai.state.scene.room")
            run.check("metric scale applied", 5 < room["width"] < 7 and 2.3 < room["height"] < 3, json.dumps(room))
            run.shot("09-imported-worldbuilder")
            sofa = next(o for o in objs if o["mesh_name"].endswith("sofa"))
            page.evaluate("id => window.__stageai.select(id)", sofa["id"])
            if not page.is_visible("#pX"):
                page.click("#posDetails > summary")
            page.fill("#pX", str(round(sofa["position"][0] + 0.5, 3))); page.press("#pX", "Enter")
            page.click("#viewMenuBtn"); page.click("label.switch:has(#vCeiling)"); page.click("#viewMenuBtn")
            page.keyboard.press("Control+s"); page.wait_for_selector("#saveState.ok")
            run.shot("10-imported-edited")
            with page.expect_download(timeout=120000) as dl:
                page.click("#exportBtn")
            path2 = out / "export-imported.glb"
            dl.value.save_as(str(path2))
            rep2 = glbmod.verify_export(path2.read_bytes())
            run.check("imported export keeps names + textures", "Sofa" in rep2["node_names"] and rep2["textures"] >= 40,
                      f"{rep2['meshes']} meshes, {rep2['textures']} textures")
            run.check("ceiling switch does not drop ceiling from export",
                      any("ceiling" in n.lower() for n in rep2["node_names"]))
            import trimesh
            sc = trimesh.load(io.BytesIO(path2.read_bytes()), file_type="glb", force="scene")
            moved = [n for n in sc.graph.nodes_geometry if "sofa" in n.lower()]
            run.check("independent reader opens export", len(sc.graph.nodes_geometry) >= 43 and bool(moved))
        except Exception as e:  # record, don't hide
            traceback.print_exc()
            run.check("run completed without exception", False, repr(e))
            run.shot("zz-failure")
        errors = [c for c in run.console if c.startswith(("error", "pageerror"))]
        run.check("no JavaScript errors in console", not errors, " | ".join(errors[:5]))
        browser.close()

    report = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "url": a.url,
              "passed": sum(r["ok"] for r in run.results), "failed": sum(not r["ok"] for r in run.results),
              "results": run.results, "console": run.console}
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print(f"\n{report['passed']} passed, {report['failed']} failed -> {out / 'report.json'}")
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
