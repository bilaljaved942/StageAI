"""Step 2: label every pixel (wall, floor, window, door, ...) with SegFormer trained on ADE20K."""

from functools import lru_cache

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from transformers import AutoImageProcessor, SegformerForSemanticSegmentation

from stageai.config import (
    BATHROOM_FIXTURES,
    FLOOR_CLASSES,
    KITCHEN_FIXTURES, KITCHEN_ONLY, BATHROOM_ONLY,
    SEGMENTATION_MODEL,
    STRUCTURE_CLASSES,
    WALL_CLASSES,
    get_device,
)


@lru_cache(maxsize=1)
def _load():
    device = get_device()
    processor = AutoImageProcessor.from_pretrained(SEGMENTATION_MODEL)
    model = SegformerForSemanticSegmentation.from_pretrained(SEGMENTATION_MODEL).to(device).eval()
    # ADE20K names; 'bed ' has a trailing space in the config, so strip.
    id2label = {int(k): v.strip() for k, v in model.config.id2label.items()}
    return processor, model, id2label, device


@torch.inference_mode()
def segment(img: Image.Image) -> tuple[np.ndarray, dict[int, str]]:
    """Return (label_map HxW of class ids, id->name)."""
    processor, model, id2label, device = _load()
    inputs = processor(images=img, return_tensors="pt").to(device)
    logits = model(**inputs).logits  # (1, 150, h/4, w/4)
    logits = F.interpolate(logits, size=(img.height, img.width), mode="bilinear", align_corners=False)
    label_map = logits.argmax(dim=1)[0].cpu().numpy().astype(np.int32)
    return label_map, id2label


def class_mask(label_map: np.ndarray, id2label: dict[int, str], names: set[str]) -> np.ndarray:
    ids = [i for i, n in id2label.items() if n in names]
    return np.isin(label_map, ids)


def group_masks(label_map: np.ndarray, id2label: dict[int, str]) -> dict[str, np.ndarray]:
    """Collapse 150 classes into the groups StageAI cares about."""
    floor = class_mask(label_map, id2label, FLOOR_CLASSES)
    wall = class_mask(label_map, id2label, WALL_CLASSES)
    structure = class_mask(label_map, id2label, STRUCTURE_CLASSES)
    kitchen = class_mask(label_map, id2label, KITCHEN_FIXTURES)
    bath = class_mask(label_map, id2label, BATHROOM_FIXTURES)
    fixture = kitchen | bath
    other = ~(floor | wall | structure | fixture)
    return {
        "floor": floor,
        "wall": wall,
        "structure": structure,
        "fixture": fixture,
        "kitchen_fixture": kitchen,
        "bathroom_fixture": bath,
        "kitchen_only": class_mask(label_map, id2label, KITCHEN_ONLY),
        "bathroom_only": class_mask(label_map, id2label, BATHROOM_ONLY),
        "other": other,
    }


def class_coverage(label_map: np.ndarray, id2label: dict[int, str], top_k: int = 10) -> list[tuple[str, float]]:
    """Share of the image each class covers, largest first (for the report)."""
    ids, counts = np.unique(label_map, return_counts=True)
    total = label_map.size
    pairs = sorted(((id2label[int(i)], c / total) for i, c in zip(ids, counts)), key=lambda p: -p[1])
    return [(n, round(float(s), 4)) for n, s in pairs[:top_k]]
