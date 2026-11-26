"""Start StageAI on 127.0.0.1 and open the browser once the server answers.

  python scripts/serve.py [--port 5174] [--no-browser]
Stop with Ctrl+C.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def open_when_ready(url: str) -> None:
    for _ in range(150):
        try:
            with urllib.request.urlopen(url + "api/health", timeout=1) as r:
                if r.status == 200:
                    webbrowser.open(url)
                    return
        except OSError:
            time.sleep(0.2)
    print("StageAI did not answer in time; open", url, "manually.")


def main() -> int:
    ap = argparse.ArgumentParser(description="Run StageAI locally")
    ap.add_argument("--port", type=int, default=int(os.environ.get("STAGEAI_PORT", 5174)))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    import uvicorn
    url = f"http://{a.host}:{a.port}/"
    print(f"StageAI running at {url}  (Ctrl+C to stop)", flush=True)
    if not a.no_browser:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    uvicorn.run("stageai.server:app", host=a.host, port=a.port, log_level="warning", workers=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
