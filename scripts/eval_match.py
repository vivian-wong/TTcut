#!/usr/bin/env python3
"""Score the committed rally segmenters on a cached match, without refitting anything.

    .venv/bin/python scripts/eval_match.py \
        --cache artifacts/match2/<stem>-<key>.meta.json \
        --gt artifacts/match2/rallies_betterplay.json --pose artifacts/match2/pose.npz

Missed rallies come first: a rally absent from the export is the one error a user cannot see.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "worker"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rally_cache import load_points  # noqa: E402
from rally_eval import io, metrics  # noqa: E402
from ttcut_worker.calibration import TableCalibration  # noqa: E402
from ttcut_worker.pose import PoseSignals  # noqa: E402
from ttcut_worker.rallies import group_rallies  # noqa: E402
from ttcut_worker.rally_params import (  # noqa: E402
    DEFAULT_RALLY_PARAMS, POSE_RALLY_PARAMS, RallyParams,
)
from ttcut_worker.table_geometry import resolve_net_geometry  # noqa: E402


def overlap(a, b) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--gt", type=Path, required=True)
    parser.add_argument("--pose", type=Path)
    parser.add_argument("--json", type=Path, help="write per-model clip lists here")
    parser.add_argument("--params", type=Path, action="append", default=[],
                        help="rally_fit --out JSON to score instead of the committed parameters")
    args = parser.parse_args()

    meta = json.loads(args.cache.read_text())
    trajectory = args.cache.with_name(args.cache.name.replace(".meta.json", ".trajectory.npz"))
    points = load_points(trajectory)
    value = meta["calibration"]
    calibration = TableCalibration.from_points(
        value["video_width"], value["video_height"], value["points"])
    geometry = resolve_net_geometry(calibration)
    truth, truth_meta = io.load_intervals(args.gt)
    duration = float(truth_meta.get("source_duration_seconds") or meta["duration_seconds"])
    print(f"{len(truth)} ground-truth rallies, {sum(b - a for a, b in truth):.0f}s; "
          f"net axis {geometry.axis}")

    pose = PoseSignals.load(args.pose) if args.pose else None
    models = [("ball only", DEFAULT_RALLY_PARAMS, None)]
    if pose is not None:
        models.append(("ball + pose", POSE_RALLY_PARAMS, pose))
    if args.params:
        models = []
        for path in args.params:
            fitted = json.loads(path.read_text())["params"]
            params = RallyParams(**{key: tuple(value) if isinstance(value, list) else value
                                    for key, value in fitted.items()})
            if params.uses_pose and pose is None:
                parser.error(f"{path} needs --pose")
            models.append((path.stem, params, pose if params.uses_pose else None))
    report = {}
    for name, params, pose in models:
        rallies = group_rallies(meta["bounce_frames"], points, calibration=calibration,
                                net_geometry=geometry, params=params,
                                duration_seconds=duration, pose=pose)
        clips = [(r.start_time, r.end_time) for r in rallies]
        missed = [g for g in truth if not any(overlap(g, c) > 0.2 for c in clips)]
        junk = [c for c in clips if not any(overlap(g, c) > 0.2 for g in truth)]
        shape = metrics.structure(clips, truth)
        frame = metrics.frame_scores(clips, truth, duration)
        print(f"\n{name}: {len(missed)} of {len(truth)} rallies missed, {len(junk)} junk clips, "
              f"{len(clips)} clips; frame IoU {frame['iou']:.3f} "
              f"(recall {frame['recall']:.3f}, precision {frame['precision']:.3f}); "
              f"split {shape['splits']} merged {shape['merges']}")
        if missed:
            print("  missed: " + ", ".join(f"{clock(a)}-{clock(b)}" for a, b in missed))
        report[name] = {"clips": clips, "missed": missed, "junk": junk}
    if args.json:
        args.json.write_text(json.dumps(report, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
