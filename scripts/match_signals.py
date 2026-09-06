#!/usr/bin/env python3
"""Per-point signals for reconstructing a match score from a cut video.

Two facts about table tennis make the score recoverable from ball bounces alone:

* a **serve** bounces on the server's own side first, so the first on-table bounce of a point
  identifies the server -- and service rotation is rigid (every 2 points, every 1 from 10-10);
* the **last** on-table bounce of a point is on the side of whoever then failed to return it,
  so the *other* side won the point.

    .venv/bin/python scripts/match_signals.py \
        --cache artifacts/rally-cache/IMG_4833-<key>.meta.json \
        --clips IMG_4833_rallies_betterplay.json --out artifacts/match/signals.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "worker"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rally_cache import load_points  # noqa: E402
from rally_eval import io  # noqa: E402
from ttcut_worker.blurball_bounce import TABLE_LENGTH_MARGIN_CM, TABLE_WIDTH_MARGIN_CM  # noqa: E402
from ttcut_worker.calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM, TableCalibration  # noqa: E402
from ttcut_worker.rally_features import rally_features  # noqa: E402
from ttcut_worker.rally_params import RECALL_BIASED_RALLY_PARAMS  # noqa: E402
from ttcut_worker.rally_segmenter import segment  # noqa: E402
from ttcut_worker.table_geometry import resolve_net_geometry  # noqa: E402

NEAR, FAR = 0, 1
# A let is a replayed serve: short, few bounces, and the same player serves again.
# A let is a serve replayed after touching the net: the rally never develops, so it is short
# and carries very few bounces. These are the 10th-percentile marks of the real clips, not
# the median -- a threshold near the median would match 40% of ordinary points.
LET_SHORT_SECONDS = 5.0
LET_MAX_BOUNCES = 3
# A let is followed by its replay within about a second; ordinary points are ~6s apart.
LET_REPLAY_GAP_SECONDS = 2.5


def load(cache_path: Path, clips_path: Path):
    meta = json.loads(cache_path.read_text())
    trajectory = cache_path.with_name(cache_path.name.replace(".meta.json", ".trajectory.npz"))
    points = load_points(trajectory)
    calibration_meta = meta["calibration"]
    calibration = TableCalibration.from_points(
        calibration_meta["video_width"], calibration_meta["video_height"],
        calibration_meta["points"])
    clips, _ = io.load_intervals(clips_path)
    return meta, points, calibration, clips


def bounce_table(points, bounce_frames, calibration, geometry):
    """Every detected bounce as (time, side, confidence), keeping only on-table landings."""
    by_frame = {point.frame: point for point in points}
    found = [by_frame[frame] for frame in bounce_frames if frame in by_frame]
    if not found:
        return np.zeros(0), np.zeros(0, dtype=int), np.zeros(0)
    table_x, table_y = calibration.image_to_table_array(
        [point.x for point in found], [point.y for point in found])
    on_table = (
        (np.abs(table_x - TABLE_LENGTH_CM / 2) <= TABLE_LENGTH_CM / 2 + TABLE_LENGTH_MARGIN_CM)
        & (np.abs(table_y - TABLE_WIDTH_CM / 2) <= TABLE_WIDTH_CM / 2 + TABLE_WIDTH_MARGIN_CM))
    offset = np.where(geometry.axis == "length", table_x, table_y) - geometry.position_cm
    times = np.array([point.time for point in found])
    confidence = np.array([point.confidence for point in found])
    side = (offset > 0).astype(int)
    return times[on_table], side[on_table], confidence[on_table]


def play_end(points, clip, bounce_frames, calibration, geometry) -> float | None:
    """When the rally actually stops, which is earlier than the clip ends.

    BetterPlay pads its clips, and the ball keeps bouncing during that pad -- picking up a
    stray bounce after the point is over would invert the winner. Re-running the segmenter on
    just this clip finds where play stops.
    """
    start, end = clip
    window = [p for p in points if start <= p.time < end]
    if len(window) < 30:
        return None
    # bounce_rate carries the largest weight in the fitted model, so the window's own bounces
    # have to be passed in -- without them nothing ever scores as play.
    frames = {p.frame for p in window}
    inside = [f for f in bounce_frames if f in frames]
    features = rally_features(window, inside, calibration, geometry)
    runs = segment(features, RECALL_BIASED_RALLY_PARAMS, None)
    return max(run[1] for run in runs) if runs else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--clips", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    meta, points, calibration, clips = load(args.cache, args.clips)
    geometry = resolve_net_geometry(calibration)
    times, sides, confidence = bounce_table(points, meta["bounce_frames"], calibration, geometry)
    print(f"{len(clips)} clips, {len(times)} on-table bounces, net axis {geometry.axis}")

    records = []
    changed = 0
    for index, (start, end) in enumerate(clips):
        # A let is re-served almost at once, so the clip that follows it starts unusually
        # soon. The median gap between points is 6s; a let-replay pair is around 1s.
        gap_after = (clips[index + 1][0] - end) if index + 1 < len(clips) else None
        inside = (times >= start) & (times < end)
        stop = play_end(points, (start, end), meta["bounce_frames"], calibration, geometry)
        trimmed = inside & (times < stop) if stop is not None else inside
        if not trimmed.any():           # trimming removed everything; keep the untrimmed view
            trimmed = inside
        clip_bounces = int(inside.sum())

        serve_side = int(sides[inside][0]) if clip_bounces else None
        serve_lag = float(times[inside][0] - start) if clip_bounces else None
        loser_all = int(sides[inside][-1]) if clip_bounces else None
        loser_trimmed = int(sides[trimmed][-1]) if trimmed.any() else None
        if loser_all is not None and loser_trimmed is not None and loser_all != loser_trimmed:
            changed += 1

        duration = end - start
        records.append({
            "clip": index + 1,
            "start_seconds": round(start, 3),
            "end_seconds": round(end, 3),
            "duration_seconds": round(duration, 3),
            "play_end_seconds": round(stop, 3) if stop is not None else None,
            "bounces": clip_bounces,
            "bounces_in_play": int(trimmed.sum()),
            "serve_side": serve_side,
            "serve_lag_seconds": round(serve_lag, 3) if serve_lag is not None else None,
            "serve_confidence": float(confidence[inside][0]) if clip_bounces else 0.0,
            "loser_side": loser_trimmed,
            "loser_side_untrimmed": loser_all,
            "loser_confidence": float(confidence[trimmed][-1]) if trimmed.any() else 0.0,
            # A let repeats the serve, so it is short, has few bounces, and its server matches
            # the previous point's. The server test is applied by the decoder, which knows the
            # rotation; here we score only what a single clip can show.
            # Graded, not boolean: the decoder combines this with the serve-repetition test,
            # which is the actual discriminator. Shape alone cannot identify a let.
            "gap_after_seconds": round(gap_after, 3) if gap_after is not None else None,
            "let_shape": round(
                max(0.0, 1.0 - duration / LET_SHORT_SECONDS)
                + max(0.0, 1.0 - clip_bounces / (LET_MAX_BOUNCES + 1))
                + (2.0 * max(0.0, 1.0 - gap_after / LET_REPLAY_GAP_SECONDS)
                   if gap_after is not None else 0.0), 3),
        })

    print(f"clips whose winner changes once post-roll bounces are trimmed: {changed}"
          f" ({changed / len(clips) * 100:.0f}%)")
    resolved = sum(1 for r in records if r["play_end_seconds"] is not None)
    print(f"play end resolved for {resolved}/{len(clips)} clips")
    ranked = sorted(records, key=lambda r: -r["let_shape"])[:5]
    print("most let-shaped clips: " + ", ".join(
        f"#{r['clip']} ({r['duration_seconds']:.1f}s, {r['bounces']}b, {r['let_shape']:.2f})"
        for r in ranked))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "source": meta["video"],
        "net_axis": geometry.axis,
        "net_source": geometry.source,
        "clip_count": len(records),
        "winner_changed_by_trim": changed,
        "clips": records,
    }, indent=2) + "\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
