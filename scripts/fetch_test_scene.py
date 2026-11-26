"""Download the public WorldBuilder demo (living room) as a QA fixture.

Saves into tests/fixtures/worldbuilder-demo/ (git-ignored):
  living-room-photo.jpg   the input photo (Spacejoy on Unsplash, via the demo)
  scene_lite.glb          WorldBuilder's reconstructed scene
  layout.json             {"estimated_metric_scale": ...} read from the demo
                          viewer's embedded LAYOUT, not hard-coded
  SOURCE.md               URLs and attribution

This is ONLY an import fixture. It is never shown as the result of a new upload.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import requests

BASE = "https://adamrolander.github.io/worldbuilder-demo"
URLS = {
    "living-room-photo.jpg": f"{BASE}/assets/living-room-photo.jpg",
    "scene_lite.glb": f"{BASE}/living-room/scene_lite.glb",
}
OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "worldbuilder-demo"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    force = "--force" in sys.argv
    for name, url in URLS.items():
        if (OUT / name).exists() and not force:
            print(f"  have {name}")
            continue
        print(f"  downloading {url}")
        r = requests.get(url, timeout=180)
        r.raise_for_status()
        (OUT / name).write_bytes(r.content)
    page = requests.get(f"{BASE}/living-room/", timeout=60).text
    m = re.search(r'"estimated_metric_scale"\s*:\s*([0-9.eE+-]+)', page)
    if not m:
        print("Could not find estimated_metric_scale in the demo viewer page.")
        return 1
    scale = float(m.group(1))
    src = re.search(r'"metric_scale_source"\s*:\s*"([^"]*)"', page)
    (OUT / "layout.json").write_text(json.dumps({
        "estimated_metric_scale": scale,
        "metric_scale_source": src.group(1) if src else None,
        "read_from": f"{BASE}/living-room/ (embedded LAYOUT)",
    }, indent=2))
    credit = "Spacejoy on Unsplash" if re.search(r"spacejoy", page + requests.get(BASE + "/", timeout=60).text, re.I) \
        else "see the demo page (attribution not found automatically)"
    (OUT / "SOURCE.md").write_text(
        f"# WorldBuilder demo fixture\n\n- Photo: {URLS['living-room-photo.jpg']}\n"
        f"- Scene: {BASE}/living-room/\n- GLB: {URLS['scene_lite.glb']}\n"
        f"- Metric scale: {scale} (from the demo's embedded layout)\n- Photo credit: {credit}\n\n"
        "Used only as an import/test fixture. Not a result for any new upload.\n")
    print(f"Fixture ready in {OUT} (scale {scale}, credit: {credit})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
