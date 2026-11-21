"""Engine A: Nano Banana (Gemini image API). Fast previews, no GPU needed.

It edits from an instruction, so it cannot be forced to keep walls pixel-exact.
Step 7 (structure lock + QC) handles that afterwards.
"""

import io
import os
import time

from PIL import Image

from stageai.generation.base import Engine, GenerationRequest, GenerationResult
from stageai.generation.pricing import GEMINI_DEFAULT_PRICE, GEMINI_PRICE_PER_IMAGE
from stageai.generation.prompts import gemini_prompt

DEFAULT_MODEL = os.environ.get("STAGEAI_GEMINI_MODEL", "gemini-2.5-flash-image")

# Aspect ratios the API accepts; we pick the closest one to the photo.
SUPPORTED_RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"]


def closest_ratio(w: int, h: int) -> str:
    def val(r: str) -> float:
        a, b = r.split(":")
        return int(a) / int(b)
    return min(SUPPORTED_RATIOS, key=lambda r: abs(val(r) - w / h))


class GeminiEngine(Engine):
    name = "gemini"

    def __init__(self, model: str = DEFAULT_MODEL, api_key: str | None = None):
        from google import genai  # imported here so the rest of the app works without the SDK

        key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise RuntimeError("Set GEMINI_API_KEY (get one at https://aistudio.google.com/apikey)")
        self.client = genai.Client(api_key=key)
        self.model = model

    def generate(self, req: GenerationRequest) -> GenerationResult:
        from google.genai import types

        prompt = gemini_prompt(req.style, req.room_type, has_reference=req.reference_image is not None,
                              has_fixtures=req.has_fixtures)
        contents: list = [prompt, req.image]
        if req.reference_image is not None:
            contents.append(req.reference_image)

        config = types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=closest_ratio(*req.image.size)),
            seed=req.seed,
        )
        t0 = time.perf_counter()
        resp = self.client.models.generate_content(model=self.model, contents=contents, config=config)
        seconds = time.perf_counter() - t0

        out = _first_image(resp)
        if out is None:
            reason = getattr(resp.candidates[0], "finish_reason", "unknown") if resp.candidates else "no candidates"
            raise RuntimeError(f"Gemini returned no image (finish_reason={reason})")

        raw_size = out.size
        # Gemini returns its own size; bring it back to the input size so masks line up.
        out = out.convert("RGB").resize(req.image.size, Image.LANCZOS)

        price = GEMINI_PRICE_PER_IMAGE.get(self.model)
        usage = resp.usage_metadata
        return GenerationResult(
            image=out,
            engine=self.name,
            model=self.model,
            seed=req.seed,
            seconds=round(seconds, 2),
            cost_usd=price if price is not None else GEMINI_DEFAULT_PRICE,
            prompt=prompt,
            meta={
                "raw_output_size": list(raw_size),
                "price_is_estimate": price is None,
                "prompt_tokens": getattr(usage, "prompt_token_count", None),
                "output_tokens": getattr(usage, "candidates_token_count", None),
            },
        )


def _first_image(resp) -> Image.Image | None:
    for cand in resp.candidates or []:
        for part in (cand.content.parts if cand.content else []) or []:
            if part.inline_data and part.inline_data.data:
                return Image.open(io.BytesIO(part.inline_data.data))
    return None
