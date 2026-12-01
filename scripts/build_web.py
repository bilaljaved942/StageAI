"""Build the static web demo (Vercel) into dist/.

    python3 scripts/build_web.py

- copies the editor (stageai/static) and the browser back end (web/sw.js)
- adds the ready-made models: copies stageai/static/models if present, otherwise downloads them
- writes dist/catalog.json (models with sizes and URLs)
- tags every script/stylesheet URL with a content hash and boots the service worker before the app
Standard library only, so it runs on a bare build machine.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "stageai" / "static"
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT / "scripts"))
import fetch_models  # noqa: E402

BOOT = """<script>window.STAGEAI_WEB = true;</script>
<script type="module">
  const start = () => import('/app.js?v=__V__');
  const fail = (msg) => { document.body.classList.remove('no-room');
    document.body.innerHTML = `<div style="padding:40px;font:18px system-ui">${msg}</div>`; };
  if (!('serviceWorker' in navigator) || !window.indexedDB) {
    fail('This browser can\\'t store rooms (private window or very old browser). Open StageAI in a normal Chrome, Edge, Firefox or Safari window.');
  } else {
    try {
      await navigator.serviceWorker.register('/sw.js?v=__V__', { scope: '/' });
      if (!navigator.serviceWorker.controller) {
        await new Promise((r) => { navigator.serviceWorker.addEventListener('controllerchange', r, { once: true }); setTimeout(r, 5000); });
      }
      if (!navigator.serviceWorker.controller) location.reload();
      else start();
    } catch (e) { fail('StageAI could not start its browser storage: ' + e.message); }
  }
</script>"""


def main() -> int:
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(STATIC, DIST, ignore=shutil.ignore_patterns("models", "*.map", ".DS_Store"))
    shutil.copy2(ROOT / "web" / "sw.js", DIST / "sw.js")

    models = json.loads((ROOT / "stageai" / "catalog" / "models.json").read_text())["models"]
    out = DIST / "models"
    out.mkdir()
    local = STATIC / "models"
    todo = []
    for m in models:
        src = local / m["id"]
        if (src / "meta.json").exists():
            shutil.copytree(src, out / m["id"])
        else:
            todo.append(m)
    if todo:
        print(f"Downloading {len(todo)} models from Poly Haven…", flush=True)
        s = fetch_models.make_session()
        with ThreadPoolExecutor(8) as ex:
            for r in ex.map(lambda m: _safe(m, s, out), todo):
                print(r, flush=True)
    cat = []
    for m in models:
        meta = out / m["id"] / "meta.json"
        if not meta.exists():
            continue
        dims = json.loads(meta.read_text())["dims"]
        cat.append({**m, "dims": dims, "url": f"models/{m['id']}/{m['id']}.gltf", "thumb": f"models/{m['id']}/thumb.png"})
    (DIST / "catalog.json").write_text(json.dumps({"models": cat}))

    files = sorted([*DIST.glob("*.js"), *DIST.glob("vendor/*.js"), *DIST.glob("*.css")])
    h = hashlib.sha1()
    for f in files:
        h.update(f.name.encode()); h.update(f.read_bytes())
    v = h.hexdigest()[:10]
    imports = {"three": f"/vendor/three.module.js?v={v}"}
    for f in files:
        if f.suffix == ".js" and f.name != "sw.js":
            rel = f.relative_to(DIST).as_posix()
            imports[f"/{rel}"] = f"/{rel}?v={v}"
    html = (DIST / "index.html").read_text(encoding="utf-8")
    html = re.sub(r'<script type="importmap">.*?</script>',
                  lambda _: '<script type="importmap">' + json.dumps({"imports": imports}) + "</script>", html, flags=re.S)
    html = html.replace('href="style.css"', f'href="/style.css?v={v}"')
    html, n = re.subn(r'<script type="module" src="app.js"></script>', lambda _: BOOT.replace("__V__", v), html)
    if n != 1:
        print("index.html: app script tag not found", file=sys.stderr)
        return 1
    (DIST / "index.html").write_text(html, encoding="utf-8")
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file()) / 1e6
    print(f"Built {DIST} ({len(cat)} models, {size:.0f} MB, version {v})")
    return 0 if len(cat) == len(models) else 1


def _safe(m, s, out):
    try:
        return fetch_models.fetch(m, "1k", s, out)
    except Exception as e:  # report, keep going
        return f"FAIL {m['id']}: {e}"


if __name__ == "__main__":
    sys.exit(main())
