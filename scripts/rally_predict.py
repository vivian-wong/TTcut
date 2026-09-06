#!/usr/bin/env python3
"""Run the shipped segmenter over a cached trajectory and write a worker-shaped rally list.

    .venv/bin/python scripts/rally_predict.py \
        --cache artifacts/rally-cache/IMG_4833-<key>.meta.json --out predicted.json

Calls the real ``group_rallies``, so what this scores is what the product emits.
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
from ttcut_worker.calibration import TableCalibration  # noqa: E402
from ttcut_worker.rallies import group_rallies  # noqa: E402
from ttcut_worker.rally_params import DEFAULT_RALLY_PARAMS  # noqa: E402
from ttcut_worker.table_geometry import resolve_net_geometry  # noqa: E402


def predict(meta_path: Path, legacy: bool = False):
    meta = json.loads(meta_path.read_text())
    trajectory = meta_path.with_name(meta_path.name.replace(".meta.json", ".trajectory.npz"))
    points = load_points(trajectory)
    calibration_meta = meta["calibration"]
    calibration = TableCalibration.from_points(
        calibration_meta["video_width"], calibration_meta["video_height"],
        calibration_meta["points"])
    geometry = None if legacy else resolve_net_geometry(calibration)
    rallies = group_rallies(
        meta["bounce_frames"], points,
        calibration=None if legacy else calibration,
        net_geometry=geometry,
        params=DEFAULT_RALLY_PARAMS,
        duration_seconds=meta["video_info"]["duration_seconds"],
    )
    return rallies, meta


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--legacy", action="store_true",
                        help="use the bounce-gap fallback instead of the segmenter")
    args = parser.parse_args()

    rallies, meta = predict(args.cache, args.legacy)
    args.out.write_text(json.dumps({
        "source": Path(meta["video"]).name,
        "segmenter": "legacy_bounce_gap" if args.legacy else "features_v2",
        "source_duration_seconds": meta["video_info"]["duration_seconds"],
        "source_fps": meta["video_info"]["fps"],
        "rallies": [
            {
                "id": f"rally_{index:03d}", "index": index,
                "bounce_count": rally.bounce_count,
                "start_time_seconds": round(rally.start_time, 6),
                "end_time_seconds": round(rally.end_time, 6),
            }
            for index, rally in enumerate(rallies, start=1)
        ],
    }, indent=2) + "\n")
    total = sum(r.end_time - r.start_time for r in rallies)
    print(f"{len(rallies)} rallies, {total:.1f}s -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
