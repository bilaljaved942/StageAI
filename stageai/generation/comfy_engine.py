"""Engine B: SDXL + ControlNet (depth + lines) + inpainting, run through ComfyUI.

Unlike Nano Banana, it can only paint inside the mask, and ControlNet holds the
furniture to the room's real perspective.
"""

import os

import numpy as np
from PIL import Image

from stageai.generation.base import Engine, GenerationRequest, GenerationResult
from stageai.generation.comfy_client import ComfyClient
from stageai.generation.comfy_workflow import CHECKPOINT, PREVIEW, QUALITY, SDXLSettings, build_workflow
from stageai.generation.pricing import GPU_PRICE_PER_HOUR
from stageai.generation.prompts import sdxl_prompts

SDXL_PIXELS = 1024 * 1024  # SDXL was trained around 1 megapixel


def sdxl_size(w: int, h: int) -> tuple[int, int]:
    """Scale to ~1MP, sides rounded to multiples of 64 (what SDXL likes)."""
    scale = (SDXL_PIXELS / (w * h)) ** 0.5
    return max(64, round(w * scale / 64) * 64), max(64, round(h * scale / 64) * 64)


class ComfySDXLEngine(Engine):
    name = "sdxl"

    def __init__(self, url: str | None = None, gpu: str | None = None, settings: SDXLSettings | None = None,
                 preview: bool = False):
        if preview:
            self.name = "sdxl-preview"
        self.client = ComfyClient(url or os.environ.get("STAGEAI_COMFY_URL", "http://127.0.0.1:8188"))
        self.gpu = gpu or os.environ.get("STAGEAI_GPU", "local-mac")
        self.settings = settings or (PREVIEW if preview else QUALITY)
        if not self.client.is_up():
            raise RuntimeError(f"ComfyUI is not running at {self.client.url}. Start it with scripts/start_comfy.sh")

    def generate(self, req: GenerationRequest) -> GenerationResult:
        size = sdxl_size(*req.image.size)
        tag = f"{os.getpid()}_{req.seed}"

        def up(img: Image.Image, name: str, resample=Image.LANCZOS) -> str:
            return self.client.upload(img.convert("RGB").resize(size, resample), f"stageai_{tag}_{name}.png")

        room = up(req.image, "room")
        depth = up(Image.fromarray((req.depth * 255).astype(np.uint8)), "depth")
        lines = up(Image.fromarray(req.lines), "lines")
        mask = up(Image.fromarray(req.paint_mask.astype(np.uint8) * 255), "mask", Image.NEAREST)

        positive, negative = sdxl_prompts(req.style, req.room_type, req.has_fixtures)
        graph = build_workflow(
            room_image=room, depth_image=depth, lines_image=lines, mask_image=mask,
            positive=positive, negative=negative, seed=req.seed, settings=self.settings,
            lora=req.style.lora, filename_prefix=f"stageai_{tag}",
        )
        out, seconds = self.client.run(graph)
        out = out.resize(req.image.size, Image.LANCZOS)

        cost = seconds / 3600 * GPU_PRICE_PER_HOUR.get(self.gpu, 0.0)
        return GenerationResult(
            image=out,
            engine=self.name,
            model=CHECKPOINT + (f" + {self.settings.speed_lora}" if self.settings.speed_lora else ""),
            seed=req.seed,
            seconds=round(seconds, 2),
            cost_usd=round(cost, 5),
            prompt=positive,
            meta={"negative": negative, "gen_size": list(size), "gpu": self.gpu,
                  "settings": vars(self.settings), "lora": req.style.lora, "workflow": graph},
        )
