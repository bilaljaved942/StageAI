"""Browser check of the ready-made 3D models (scripts/fetch_models.py must have run).
  python scripts/models_smoke.py [--url http://127.0.0.1:5174/] [--out test-results/models]
Adds real models to an empty room, recolours one, saves, reopens and exports a GLB,
then deletes the test room. Writes screenshots and report.json."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stageai import glb as glbmod  # noqa: E402

WANT = ["Sofa_01", "modern_coffee_table_01", "GreenChair_01", "potted_plant_02", "ornate_mirror_01", "modern_ceiling_lamp_01"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:5174/")
    ap.add_argument("--out", default="test-results/models")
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
        page.goto(a.url); page.evaluate("localStorage.clear()"); page.reload(); page.wait_for_timeout(2000)
        models = page.evaluate("fetch('/api/models').then(r => r.json())")["models"]
        ids = {m["id"]: m for m in models}
        check("models are downloaded", len(models) >= 10, f"{len(models)} models")
        use = [i for i in WANT if i in ids]
        check("test models available", len(use) >= 3, ",".join(use))
        page.wait_for_selector('.lib-card[data-kind^="model:"]')
        check("library shows Real 3D cards", page.locator('.lib-card[data-kind^="model:"]').count() == len(models))

        page.click('[data-start="blank"]'); page.wait_for_timeout(1200)
        pid = page.evaluate("window.__stageai.state.pid")
        for mid in use:
            page.click(f'.lib-card[data-kind="model:{mid}"]'); page.wait_for_timeout(400)
        page.wait_for_function(f"() => window.__stageai.viewer.objects.size === {len(use)}", timeout=30000)
        page.wait_for_timeout(2500)
        page.screenshot(path=str(out / "01-models.png"))
        objs = page.evaluate("window.__stageai.state.scene.objects")
        check("models added with real sizes", all(o["model"] in ids and o["dimensions"] == ids[o["model"]]["dims"] for o in objs))
        missing = page.evaluate("[...window.__stageai.viewer.objects.values()].filter(e => e.root.getObjectByName('Missing mesh')).length")
        check("every model loaded (no placeholders)", missing == 0, f"{missing} placeholders")
        by = {o["model"]: o for o in objs}
        if "ornate_mirror_01" in by:
            m = by["ornate_mirror_01"]
            check("wall item hangs on the back wall", m["position"][1] > 0.5 and m["position"][2] < -1.5, m["position"])
        if "modern_ceiling_lamp_01" in by:
            m = by["modern_ceiling_lamp_01"]
            check("ceiling item hangs from the ceiling", abs(m["position"][1] + m["dimensions"][1] - 2.7) < 0.01, m["position"])

        # recolour the first one with the colour picker
        page.evaluate(f"window.__stageai.select({json.dumps(objs[0]['id'])})")
        page.evaluate("""() => { const i = document.getElementById('pColor'); i.value = '#2f6f8f'; i.dispatchEvent(new Event('change')); }""")
        page.wait_for_timeout(1500)
        tint = page.evaluate(f"window.__stageai.state.scene.objects.find(o => o.id === {json.dumps(objs[0]['id'])}).tint")
        check("colour picker recolours a real model", tint == "#2f6f8f", tint)
        page.screenshot(path=str(out / "02-recoloured.png"))

        page.evaluate("window.__stageai.save()"); page.wait_for_timeout(1200)
        page.reload(); page.wait_for_timeout(1500)
        page.wait_for_function(f"() => window.__stageai.viewer.objects.size === {len(use)}", timeout=30000)
        again = page.evaluate("window.__stageai.state.scene.objects")
        check("saved room reopens with models and colour", [o["model"] for o in again] == [o["model"] for o in objs]
              and again[0]["tint"] == "#2f6f8f")

        with page.expect_download(timeout=120000) as d:
            page.click("#exportBtn")
        path = out / "export.glb"
        d.value.save_as(path)
        rep = glbmod.verify_export(path.read_bytes())
        check("GLB export has the models with textures", rep["textures"] >= len(use), f"{rep['textures']} textures, {path.stat().st_size // 1024} KB")
        names = set(rep["node_names"])
        check("GLB export keeps model names", all(o["name"] in names for o in objs))

        page.evaluate(f"fetch('/api/projects/{pid}', {{method: 'DELETE'}})"); page.wait_for_timeout(500)
        check("no JavaScript errors", not errors, "; ".join(errors[:3]))
        b.close()
    (out / "report.json").write_text(json.dumps(results, indent=1))
    bad = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(bad)} passed, {len(bad)} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
