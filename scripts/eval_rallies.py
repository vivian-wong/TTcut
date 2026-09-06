#!/usr/bin/env python3
"""Score a rally-detection result against ground truth.

    .venv/bin/python scripts/eval_rallies.py \
        --pred IMG_4833_ttcut_gt1.json --gt IMG_4833_rallies_betterplay.json

Duration and frame rate are read from the ground-truth file when it carries them, so the
common case needs no flags.  ``--min-iou`` makes this exit non-zero when the floor is not
met, so the same entry point works as a CI gate.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rally_eval import io, metrics, report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pred", required=True)
    parser.add_argument("--gt", required=True)
    parser.add_argument("--duration-seconds", type=float)
    parser.add_argument("--fps", type=float)
    parser.add_argument("--tiou", default="0.3,0.5,0.7")
    parser.add_argument("--folds", type=int, default=0,
                        help="also score contiguous held-out blocks (the split the fitter uses)")
    parser.add_argument("--fold-guard-seconds", type=float, default=5.0)
    parser.add_argument("--json", help="write the full result here")
    parser.add_argument("--min-iou", type=float,
                        help="exit non-zero if frame IoU falls below this")
    args = parser.parse_args()

    pred, _ = io.load_intervals(Path(args.pred))
    gt, gt_meta = io.load_intervals(Path(args.gt))
    duration = args.duration_seconds or gt_meta.get("source_duration_seconds")
    if duration is None:
        parser.error("--duration-seconds is required (the ground-truth file does not carry it)")
    fps = args.fps or float(gt_meta.get("source_fps") or metrics.DEFAULT_FPS)
    thresholds = tuple(float(value) for value in args.tiou.split(","))

    result = report.evaluate(pred, gt, float(duration), fps, thresholds)
    print(report.render(result, f"{Path(args.pred).name}  vs  {Path(args.gt).name}"))

    if args.folds:
        print()
        per_fold = []
        for index, window in enumerate(metrics.fold_bounds(float(duration), args.folds), start=1):
            fold_pred = metrics.clip_to_window(pred, window, args.fold_guard_seconds)
            fold_gt = metrics.clip_to_window(gt, window, args.fold_guard_seconds)
            span = window[1] - window[0]
            shifted_pred = [(a - window[0], b - window[0]) for a, b in fold_pred]
            shifted_gt = [(a - window[0], b - window[0]) for a, b in fold_gt]
            scores = metrics.frame_scores(shifted_pred, shifted_gt, span, fps)
            per_fold.append(scores["iou"])
            print(f"fold {index}  {window[0]:7.1f}-{window[1]:7.1f}s   "
                  f"IoU {scores['iou']:.4f}  P {scores['precision']:.4f}  R {scores['recall']:.4f}"
                  f"   gt {scores['gt_seconds']:.0f}s")
        spread = max(per_fold) - min(per_fold)
        print(f"folds        mean {sum(per_fold) / len(per_fold):.4f}  "
              f"min {min(per_fold):.4f}  max {max(per_fold):.4f}  spread {spread:.4f}")
        result["folds"] = {"iou": per_fold, "spread": spread}

    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n")

    if args.min_iou is not None and result["frame"]["iou"] < args.min_iou:
        print(f"\nFAIL: frame IoU {result['frame']['iou']:.4f} < floor {args.min_iou:.4f}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
