"""Stage an empty room: analysis (Steps 1-5) + generation (Step 6) + lock/QC/retry (Step 7).

    python scripts/stage.py room.jpg --style modern --engine preview      # ~1 min, SDXL-Lightning
    python scripts/stage.py room.jpg --style modern --engine sdxl         # ~3.5 min, full quality
    python scripts/stage.py room.jpg --style luxury --engine sdxl --room bedroom --attempts 3
    python scripts/stage.py room.jpg --engine gemini                      # needs GEMINI_API_KEY
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from stageai.analysis.pipeline import analyze  # noqa: E402
from stageai.config import ROOM_TYPES  # noqa: E402
from stageai.generation.prompts import available_styles, load_style  # noqa: E402
from stageai.stager import stage_room  # noqa: E402


def make_engine(name: str):
    if name == "gemini":
        from stageai.generation.gemini_engine import GeminiEngine
        return GeminiEngine()
    from stageai.generation.comfy_engine import ComfySDXLEngine
    return ComfySDXLEngine(preview=(name == "preview"))


def _bgr(img) -> np.ndarray:
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def _label(img: np.ndarray, text: str, color=(0, 0, 0)) -> np.ndarray:
    img = img.copy()
    cv2.rectangle(img, (0, 0), (img.shape[1], 40), color, -1)
    cv2.putText(img, text, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    return img


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("image")
    p.add_argument("--style", default="modern", choices=available_styles())
    p.add_argument("--engine", default="preview", choices=["preview", "sdxl", "gemini"])
    p.add_argument("--room", choices=ROOM_TYPES, help="room type (default: the analysis suggestion)")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--attempts", type=int, default=3, help="max tries if the quality check fails")
    p.add_argument("--reference", help="an approved staged room, for a consistent listing style")
    p.add_argument("--out", default="outputs/staged")
    args = p.parse_args()

    a = analyze(args.image)
    room = args.room or a.room["suggestion"]
    if not args.room and a.room["needs_user_confirmation"]:
        print(f"Room type guessed as '{room}'. Pass --room to set it yourself.")

    style = load_style(args.style)
    engine = make_engine(args.engine)
    ref = Image.open(args.reference).convert("RGB") if args.reference else None
    out = Path(args.out) / Path(args.image).stem / f"{args.engine}_{style.key}"
    out.mkdir(parents=True, exist_ok=True)

    def report(n, att):
        q = att.qc
        verdict = "PASS" if q.passed else "FAIL: " + "; ".join(q.reasons)
        print(f"  attempt {n} (seed {att.seed}): {att.result.seconds:.0f}s  "
              f"ssim {q.ssim:.2f}  edges {q.edge_recall:.2f}  depth {q.depth_diff:.3f}  "
              f"furniture {sorted(q.furniture_found)}  -> {verdict}")

    print(f"{Path(args.image).name}: {room}, {style.name}, engine={args.engine}")
    res = stage_room(a, engine, style, room, seed=args.seed, max_attempts=args.attempts,
                     reference=ref, on_attempt=report)

    for i, att in enumerate(res.attempts, 1):
        att.result.image.save(out / f"attempt{i}_raw.png")
        att.final.save(out / f"attempt{i}_final.png")
    best = res.best
    best.final.save(out / "final.png")

    before = _label(_bgr(a.image), "Before")
    after = _label(_bgr(best.final), f"After: {style.name} ({args.engine})")
    cv2.imwrite(str(out / "before_after.jpg"), np.hstack([before, after]), [cv2.IMWRITE_JPEG_QUALITY, 90])

    # QC sheet: raw model output | what was kept (alpha) | final, for each attempt
    rows = []
    for i, att in enumerate(res.attempts, 1):
        tag = "PASS" if att.qc.passed else "FAIL"
        alpha = cv2.cvtColor((att.alpha * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        rows.append(np.hstack([
            _label(_bgr(att.result.image), f"#{i} raw (seed {att.seed})"),
            _label(alpha, "kept from model (white)"),
            _label(_bgr(att.final), f"#{i} locked: {tag}", (0, 110, 0) if att.qc.passed else (0, 0, 160)),
        ]))
    sheet = np.vstack(rows)
    sheet = cv2.resize(sheet, (sheet.shape[1] // 2, sheet.shape[0] // 2), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out / "qc_sheet.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])

    summary = {
        "input": str(args.image), "room_type": room, "style": style.key, "engine": args.engine,
        "passed": res.passed, "best_attempt": res.attempts.index(best) + 1,
        "total_seconds": round(res.total_seconds, 1), "total_cost_usd": round(res.total_cost, 4),
        "attempts": [{
            "seed": att.seed, "seconds": att.result.seconds, "cost_usd": att.result.cost_usd,
            "model": att.result.model, "qc": att.qc.to_dict(),
        } for att in res.attempts],
        "prompt": best.result.prompt,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    if "workflow" in best.result.meta:
        (out / "comfy_workflow_api.json").write_text(json.dumps(best.result.meta["workflow"], indent=2))

    status = "PASSED" if res.passed else "NEEDS REVIEW (no attempt passed; best one saved)"
    print(f"  => {status}. {len(res.attempts)} attempt(s), {res.total_seconds:.0f}s total -> {out}/before_after.jpg")


if __name__ == "__main__":
    main()
