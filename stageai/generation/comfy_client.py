"""Small client for ComfyUI's HTTP API (same API locally and on a rented GPU)."""

import io
import time
import uuid

import requests
from PIL import Image


class ComfyError(RuntimeError):
    pass


class ComfyClient:
    def __init__(self, url: str = "http://127.0.0.1:8188", timeout_s: int = 900):
        self.url = url.rstrip("/")
        self.timeout_s = timeout_s
        self.client_id = uuid.uuid4().hex

    def is_up(self) -> bool:
        try:
            return requests.get(f"{self.url}/system_stats", timeout=3).ok
        except requests.RequestException:
            return False

    def upload(self, img: Image.Image, name: str) -> str:
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        r = requests.post(
            f"{self.url}/upload/image",
            files={"image": (name, buf.getvalue(), "image/png")},
            data={"overwrite": "true", "type": "input"},
            timeout=60,
        )
        r.raise_for_status()
        d = r.json()
        return f"{d['subfolder']}/{d['name']}" if d.get("subfolder") else d["name"]

    def run(self, graph: dict, output_node: str = "save") -> tuple[Image.Image, float]:
        """Queue a graph, wait for it, return (first output image, seconds)."""
        r = requests.post(f"{self.url}/prompt", json={"prompt": graph, "client_id": self.client_id}, timeout=30)
        if not r.ok:
            raise ComfyError(f"ComfyUI rejected the workflow: {r.text[:800]}")
        prompt_id = r.json()["prompt_id"]

        t0 = time.perf_counter()
        while True:
            h = requests.get(f"{self.url}/history/{prompt_id}", timeout=30).json()
            if prompt_id in h:
                entry = h[prompt_id]
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    msgs = [m for m in status.get("messages", []) if m[0] == "execution_error"]
                    raise ComfyError(f"ComfyUI execution failed: {msgs[:1]}")
                if status.get("completed", True):
                    break
            if time.perf_counter() - t0 > self.timeout_s:
                raise ComfyError(f"Timed out after {self.timeout_s}s")
            time.sleep(1.0)
        seconds = time.perf_counter() - t0

        images = entry["outputs"].get(output_node, {}).get("images", [])
        if not images:
            raise ComfyError("Workflow finished but produced no image")
        info = images[0]
        v = requests.get(f"{self.url}/view", params={
            "filename": info["filename"], "subfolder": info.get("subfolder", ""), "type": info.get("type", "output"),
        }, timeout=60)
        v.raise_for_status()
        return Image.open(io.BytesIO(v.content)).convert("RGB"), seconds
