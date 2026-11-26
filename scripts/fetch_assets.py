"""Download Three.js r160 once and vendor the modules StageAI needs.

Idempotent: skips the download when every file is already present.
Usage:  python scripts/fetch_assets.py [--force]
"""
from __future__ import annotations

import io
import re
import sys
import tarfile
from pathlib import Path

import requests

VERSION = "0.160.0"
TARBALL = f"https://registry.npmjs.org/three/-/three-{VERSION}.tgz"
ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "stageai" / "static" / "vendor"

# package path -> flat vendor filename
FILES = {
    "package/build/three.module.js": "three.module.js",
    "package/examples/jsm/controls/OrbitControls.js": "OrbitControls.js",
    "package/examples/jsm/controls/TransformControls.js": "TransformControls.js",
    "package/examples/jsm/loaders/GLTFLoader.js": "GLTFLoader.js",
    "package/examples/jsm/exporters/GLTFExporter.js": "GLTFExporter.js",
    "package/examples/jsm/utils/BufferGeometryUtils.js": "BufferGeometryUtils.js",
    "package/examples/jsm/utils/TextureUtils.js": "TextureUtils.js",
    "package/LICENSE": "THREE_LICENSE.txt",
}


def flatten_imports(src: str) -> str:
    """'../utils/X.js' / './../utils/X.js' -> './X.js' for a flat directory."""
    return re.sub(r"""(from\s+['"])(?:\.{1,2}/)+(?:[\w]+/)*([\w]+\.js)(['"])""", r"\1./\2\3", src)


def main() -> int:
    force = "--force" in sys.argv
    VENDOR.mkdir(parents=True, exist_ok=True)
    if not force and all((VENDOR / name).exists() for name in FILES.values()):
        print(f"Three.js r{VERSION.split('.')[1]} already vendored in {VENDOR}")
        return 0
    print(f"Downloading {TARBALL} ...")
    r = requests.get(TARBALL, timeout=120)
    r.raise_for_status()
    with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as tar:
        for member, name in FILES.items():
            data = tar.extractfile(member)
            if data is None:
                raise SystemExit(f"missing {member} in tarball")
            text = data.read().decode("utf-8")
            if name.endswith(".js"):
                text = flatten_imports(text)
            (VENDOR / name).write_text(text, encoding="utf-8")
            print(f"  vendored {name}")
    # sanity: every relative import resolves inside the vendor dir
    for name in FILES.values():
        if not name.endswith(".js"):
            continue
        for dep in re.findall(r"""from\s+['"](\./[\w.]+)['"]""", (VENDOR / name).read_text()):
            if not (VENDOR / dep[2:]).exists():
                raise SystemExit(f"{name} imports {dep}, which is not vendored")
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
