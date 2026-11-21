"""The shared contract every generation engine follows.

Engines are swappable: the rest of the app (QC, bulk mode, cost tracker, UI)
only sees GenerationRequest in and GenerationResult out.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from stageai.generation.prompts import StylePack


@dataclass
class GenerationRequest:
    image: Image.Image            # the empty room (RGB)
    room_type: str
    style: StylePack
    paint_mask: np.ndarray        # HxW bool, True = may paint (from Step 5)
    depth: np.ndarray             # HxW float 0..1, 1 = near (Step 3a)
    lines: np.ndarray             # HxW uint8 white-on-black (Step 3b)
    seed: int = 42
    reference_image: Image.Image | None = None  # approved room, for listing consistency
    has_fixtures: bool = True     # the photo already has kitchen/bath fixtures (cabinets, counters...)


@dataclass
class GenerationResult:
    image: Image.Image            # same size as the request image
    engine: str
    model: str
    seed: int
    seconds: float
    cost_usd: float               # 0 for local runs; real API / GPU price otherwise
    prompt: str
    meta: dict = field(default_factory=dict)


class Engine(ABC):
    name: str

    @abstractmethod
    def generate(self, req: GenerationRequest) -> GenerationResult: ...
