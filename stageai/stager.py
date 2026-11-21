"""Generate -> lock -> check -> retry. The full staging loop for one room."""

from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from stageai.analysis.pipeline import RoomAnalysis
from stageai.generation.base import Engine, GenerationRequest, GenerationResult
from stageai.generation.prompts import StylePack
from stageai.qc.checks import QCReport, run_checks
from stageai.qc.lock import lock_structure

FIXTURE_SHARE = 0.01  # this much of the photo is cabinets/counters/etc. = a real fitted kitchen/bath


@dataclass
class Attempt:
    seed: int
    result: GenerationResult       # raw model output (+ time, cost)
    final: Image.Image             # after structure lock
    alpha: np.ndarray              # where the model's pixels were kept
    qc: QCReport


@dataclass
class StagingOutcome:
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def best(self) -> Attempt:
        return max(self.attempts, key=lambda a: (a.qc.passed, a.qc.score))

    @property
    def passed(self) -> bool:
        return self.best.qc.passed

    @property
    def total_cost(self) -> float:
        return sum(a.result.cost_usd for a in self.attempts)

    @property
    def total_seconds(self) -> float:
        return sum(a.result.seconds for a in self.attempts)


def stage_room(analysis: RoomAnalysis, engine: Engine, style: StylePack, room_type: str,
               seed: int = 42, max_attempts: int = 3, reference: Image.Image | None = None,
               on_attempt=None) -> StagingOutcome:
    original = np.array(analysis.image)
    has_fixtures = float(analysis.groups["fixture"].mean()) >= FIXTURE_SHARE
    qc_room = "kitchen (open)" if room_type == "kitchen" and not has_fixtures else room_type
    outcome = StagingOutcome()
    for i in range(max_attempts):
        s = seed + i * 1000
        req = GenerationRequest(image=analysis.image, room_type=room_type, style=style,
                                paint_mask=analysis.paint_mask, depth=analysis.depth,
                                lines=analysis.line_image, seed=s, reference_image=reference,
                                has_fixtures=has_fixtures)
        res = engine.generate(req)
        raw = np.array(res.image)
        final, alpha, furn = lock_structure(original, raw, analysis.paint_mask, analysis.protect_mask,
                                           floor=analysis.groups["floor"])
        qc = run_checks(original, raw, final, analysis.paint_mask, analysis.depth, furn, qc_room)
        att = Attempt(s, res, Image.fromarray(final), alpha, qc)
        outcome.attempts.append(att)
        if on_attempt:
            on_attempt(i + 1, att)
        if qc.passed:
            break
    return outcome
