"""Step 3a: estimate how far away each pixel is (Depth Anything V2)."""

from functools import lru_cache

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from transformers import AutoImageProcessor, AutoModelForDepthEstimation

from stageai.config import DEPTH_MODEL, get_device


@lru_cache(maxsize=1)
def _load():
    device = get_device()
    processor = AutoImageProcessor.from_pretrained(DEPTH_MODEL)
    model = AutoModelForDepthEstimation.from_pretrained(DEPTH_MODEL).to(device).eval()
    return processor, model, device


@torch.inference_mode()
def estimate_depth(img: Image.Image) -> np.ndarray:
    """Return an HxW float map in [0, 1], where 1 = near and 0 = far.

    That is the format depth ControlNets expect (near = bright).
    """
    processor, model, device = _load()
    inputs = processor(images=img, return_tensors="pt").to(device)
    pred = model(**inputs).predicted_depth  # (1, h, w), relative inverse depth: bigger = nearer
    pred = F.interpolate(pred[:, None], size=(img.height, img.width), mode="bicubic", align_corners=False)
    d = pred[0, 0].float().cpu().numpy()
    lo, hi = np.percentile(d, 1), np.percentile(d, 99)
    return np.clip((d - lo) / max(hi - lo, 1e-6), 0.0, 1.0)


def depth_to_image(depth: np.ndarray) -> np.ndarray:
    """Grayscale uint8 image (control image for ControlNet)."""
    return (depth * 255).astype(np.uint8)
