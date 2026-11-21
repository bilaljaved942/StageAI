"""Run room analysis (Steps 1-5) on one photo or a folder of photos.

    python scripts/analyze.py data/samples/room.jpg
    python scripts/analyze.py data/samples/            # every image in the folder
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stageai.analysis.pipeline import analyze, save  # noqa: E402

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("input", help="image file or folder")
    p.add_argument("--out", default="outputs/analysis", help="output folder")
    args = p.parse_args()

    src = Path(args.input)
    files = sorted(f for f in src.iterdir() if f.suffix.lower() in IMAGE_EXT) if src.is_dir() else [src]
    if not files:
        sys.exit(f"No images found in {src}")

    for f in files:
        a = analyze(f)
        out = save(a, Path(args.out) / f.stem)
        r, room = a.report, a.room
        confirm = "  <- please confirm" if room["needs_user_confirmation"] else ""
        print(f"\n{f.name}")
        print(f"  room:    {room['suggestion']} (via {room['source']}){confirm}")
        print(f"  clip:    {room['clip_scores']}")
        print(f"  floor {r['coverage']['floor']:.0%} | wall {r['coverage']['wall']:.0%} | "
              f"structure {r['coverage']['structure']:.0%} | paint {r['paint_share']:.0%} | locked {r['protect_share']:.0%}")
        for w in r["warnings"]:
            print(f"  WARNING: {w}")
        print(f"  time:    {r['timing_s']}")
        print(f"  saved:   {out}/panel.jpg")


if __name__ == "__main__":
    main()
