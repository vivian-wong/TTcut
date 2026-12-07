#!/usr/bin/env python3
"""Reduce Apple Vision pose output to the per-player signals the rally segmenter reads.

    swiftc -O native/pose/extract_pose.swift -o artifacts/bin/extract_pose
    artifacts/bin/extract_pose IMG_4833.MOV 10 > artifacts/pose/IMG_4833.pose.jsonl
    .venv/bin/python scripts/pose_signals.py --pose artifacts/pose/IMG_4833.pose.jsonl \
        --cache worker/tests/fixtures/rally/IMG_4833.meta.json \
        --out worker/tests/fixtures/rally/IMG_4833.pose.npz

The raw pose is ~35 MB for a 27-minute match; the signals are a few hundred KB, small enough
to keep as a regression fixture.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))

from ttcut_worker.calibration import TableCalibration  # noqa: E402
from ttcut_worker.pose import (  # noqa: E402
    PLAYER_RADIUS_FRACTION, assign_players, parse_pose_lines, player_anchors, pose_signals,
)
from ttcut_worker.table_geometry import resolve_net_geometry  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pose", type=Path, required=True, help="extract_pose JSON lines")
    parser.add_argument("--cache", type=Path, required=True,
                        help="a rally_cache .meta.json, for its calibration")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    meta = json.loads(args.cache.read_text())
    value = meta["calibration"]
    calibration = TableCalibration.from_points(
        value["video_width"], value["video_height"], value["points"])
    geometry = resolve_net_geometry(calibration, meta.get("table_analysis"))
    with args.pose.open() as handle:
        times, frames = parse_pose_lines(handle)
    anchors = player_anchors(calibration, geometry)
    players = assign_players(frames, anchors, PLAYER_RADIUS_FRACTION * calibration.video_width)
    signals = pose_signals(times, players)
    signals.save(args.out)
    found = signals.present.mean(axis=0)
    print(f"{len(times)} pose samples; players found {found[0]:.1%} / {found[1]:.1%} "
          f"of samples; anchors {[tuple(round(v) for v in a) for a in anchors]}")
    print(f"wrote {args.out} ({args.out.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
