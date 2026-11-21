"""Step 4: suggest a room type.

Two signals:
  1. Fixtures from segmentation (sink, cabinets, toilet...). Reliable: these are built in.
  2. CLIP zero-shot. Fine for kitchens and bathrooms, but an empty bedroom and an
     empty living room look the same, so for those it is only a guess and the
     user must confirm.
"""

from functools import lru_cache

import numpy as np
import torch
from PIL import Image
from transformers import CLIPModel, CLIPProcessor

from stageai.config import AMBIGUOUS_ROOM_TYPES, CLIP_MODEL, ROOM_TYPES, get_device

# If fixtures cover more than this share of the image, trust them over CLIP.
FIXTURE_THRESHOLD = 0.03
DECISIVE_SHARE = 0.005  # a toilet or stove covering 0.5% of the photo is enough


@lru_cache(maxsize=1)
def _load():
    device = get_device()
    processor = CLIPProcessor.from_pretrained(CLIP_MODEL)
    model = CLIPModel.from_pretrained(CLIP_MODEL).to(device).eval()
    return processor, model, device


@torch.inference_mode()
def clip_scores(img: Image.Image) -> dict[str, float]:
    processor, model, device = _load()
    # Several phrasings per room, averaged, give steadier results than one prompt.
    templates = ["a photo of an empty {}", "an unfurnished {} in a house for sale", "a real estate photo of a {}"]
    texts = [t.format(r) for r in ROOM_TYPES for t in templates]
    inputs = processor(text=texts, images=img, return_tensors="pt", padding=True).to(device)
    logits = model(**inputs).logits_per_image[0]  # (len(texts),)
    logits = logits.view(len(ROOM_TYPES), len(templates)).mean(dim=1)
    probs = logits.softmax(dim=0).cpu().numpy()
    return {r: round(float(p), 3) for r, p in zip(ROOM_TYPES, probs)}


def suggest_room_type(img: Image.Image, groups: dict[str, np.ndarray]) -> dict:
    kitchen_share = float(groups["kitchen_fixture"].mean())
    bath_share = float(groups["bathroom_fixture"].mean())
    scores = clip_scores(img)

    kitchen_only = float(groups["kitchen_only"].mean()) if "kitchen_only" in groups else 0.0
    bath_only = float(groups["bathroom_only"].mean()) if "bathroom_only" in groups else 0.0

    if max(kitchen_share, bath_share) > FIXTURE_THRESHOLD:
        # It has fixtures. Decide by the ones only one room has (toilet vs stove);
        # if only shared ones are seen (sink, cabinet), let CLIP pick between the two.
        if bath_only > DECISIVE_SHARE and bath_only >= kitchen_only:
            suggestion, source = "bathroom", "fixtures"
        elif kitchen_only > DECISIVE_SHARE:
            suggestion, source = "kitchen", "fixtures"
        else:
            suggestion = "bathroom" if scores["bathroom"] > scores["kitchen"] else "kitchen"
            source = "fixtures+clip"
    else:
        suggestion, source = max(scores, key=scores.get), "clip"

    return {
        "suggestion": suggestion,
        "source": source,
        "needs_user_confirmation": suggestion in AMBIGUOUS_ROOM_TYPES,
        "clip_scores": scores,
        "kitchen_fixture_share": round(kitchen_share, 4),
        "bathroom_fixture_share": round(bath_share, 4),
    }
