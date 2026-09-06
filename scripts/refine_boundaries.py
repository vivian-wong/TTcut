#!/usr/bin/env python3
"""Pin down the rally boundaries the 32x18 fingerprint cannot resolve.

Most BetterPlay cuts land on a visible jump in the cut itself.  A few land in a
stretch where the table is static and idle, so the tail of one clip and the head
of the next look alike at fingerprint resolution and the greedy run can absorb
frames from its neighbour.  For each such boundary this re-reads the disputed
window at 320x180 from all three streams and puts the boundary wherever the two
clips jointly explain the cut best.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

GRID = 32 * 18
WIDTH, HEIGHT = 320, 180
FRAME = WIDTH * HEIGHT


def window(video: Path, first_frame: int, count: int, fps: float) -> np.ndarray:
    """`count` consecutive frames from `first_frame`, top-left quarter, 320x180 grey."""
    raw = subprocess.run([
        "ffmpeg", "-hide_banner", "-v", "error",
        "-ss", f"{max(first_frame / fps - 0.5 / fps, 0):.6f}", "-i", str(video),
        "-frames:v", str(count), "-vf", f"crop=iw/2:ih/2:0:0,scale={WIDTH}:{HEIGHT}:flags=area",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ], capture_output=True, check=True).stdout
    frames = len(raw) // FRAME
    return np.frombuffer(raw[:frames * FRAME], dtype=np.uint8).reshape(frames, FRAME).astype(np.float32)


def ambiguous(cut_fp: np.ndarray, boundaries: list[int], threshold: float) -> list[int]:
    step = np.abs(np.diff(cut_fp, axis=0)).mean(axis=1)
    return [i for i, c in enumerate(boundaries) if step[c - 1] < threshold]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("result")
    parser.add_argument("--radius", type=int, default=200, help="frames to search either side")
    parser.add_argument("--step-threshold", type=float, default=3.0,
                        help="a boundary with a smaller jump than this is treated as unresolved")
    parser.add_argument("--write", action="store_true", help="apply the corrections in place")
    args = parser.parse_args()

    path = Path(args.result)
    data = json.loads(path.read_text())
    source, cut = Path(data["source"]), Path(data["cut"])
    source_fps, cut_fps = data["source_fps"], data["cut_fps"]
    rallies = data["rallies"]

    cut_fp = np.fromfile(cut.with_suffix(cut.suffix + ".fp"), dtype=np.uint8).reshape(-1, GRID).astype(np.float32)
    boundaries = [r["cut_start_frame"] for r in rallies]
    unresolved = [i for i in ambiguous(cut_fp, boundaries[1:], args.step_threshold)]
    print(f"{len(unresolved)} of {len(rallies) - 1} boundaries are unresolved at fingerprint resolution\n")

    corrections = []
    for index in unresolved:
        before, after = rallies[index], rallies[index + 1]
        boundary = after["cut_start_frame"]
        offset_before = before["source_start_frame"] - before["cut_start_frame"]
        offset_after = after["source_start_frame"] - after["cut_start_frame"]
        # keep the search inside both clips so each hypothesis stays well-defined
        radius = min(args.radius, before["frames"] - 1, after["frames"] - 1)
        low, high = boundary - radius, boundary + radius
        count = high - low

        cut_window = window(cut, low, count, cut_fps)
        before_window = window(source, low + offset_before, count, source_fps)
        after_window = window(source, low + offset_after, count, source_fps)
        usable = min(len(cut_window), len(before_window), len(after_window))
        cut_window, before_window, after_window = (a[:usable] for a in (cut_window, before_window, after_window))

        cost_before = np.abs(before_window - cut_window).mean(axis=1)
        cost_after = np.abs(after_window - cut_window).mean(axis=1)
        # cost(b) = explain [low, b) with the earlier clip and [b, high) with the later one
        prefix = np.concatenate([[0.0], np.cumsum(cost_before)])
        suffix = np.concatenate([np.cumsum(cost_after[::-1])[::-1], [0.0]])
        total = prefix + suffix
        best = int(np.argmin(total))
        shift = (low + best) - boundary
        margin = float(np.sort(total)[len(total) // 2] - total[best])
        corrections.append({"index": index, "shift": shift})
        print(f"rally {before['rally']:>3}/{after['rally']:<3} boundary at cut frame {boundary:>6} "
              f"-> {low + best:>6} ({shift:+4d} frames, {shift / cut_fps:+.3f}s), "
              f"cost {total[best]:.1f} vs {total[radius]:.1f} where it was, margin {margin:.1f}")

    if not args.write:
        print("\n(dry run; pass --write to apply)")
        return 0

    for correction in corrections:
        before, after = rallies[correction["index"]], rallies[correction["index"] + 1]
        shift = correction["shift"]
        before["frames"] += shift
        after["frames"] -= shift
        after["cut_start_frame"] += shift
        after["source_start_frame"] += shift
        for rally, fps in ((before, source_fps), (after, source_fps)):
            rally["source_end_frame"] = rally["source_start_frame"] + rally["frames"]
            rally["rally_start_seconds"] = round(rally["source_start_frame"] / fps, 3)
            rally["rally_end_seconds"] = round(rally["source_end_frame"] / fps, 3)
            rally["rally_start"] = timecode(rally["source_start_frame"] / fps)
            rally["rally_end"] = timecode(rally["source_end_frame"] / fps)
            rally["duration_seconds"] = round(rally["frames"] / fps, 3)
            rally["cut_start_seconds"] = round(rally["cut_start_frame"] / cut_fps, 3)
            rally["cut_end_seconds"] = round((rally["cut_start_frame"] + rally["frames"]) / cut_fps, 3)
    data["kept_seconds"] = round(sum(r["duration_seconds"] for r in rallies), 3)
    data["boundaries_refined"] = len(corrections)
    path.write_text(json.dumps(data, indent=2) + "\n")
    print(f"\napplied {len(corrections)} corrections to {path}")
    return 0


def timecode(seconds: float) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours):02d}:{int(minutes):02d}:{secs:06.3f}"


if __name__ == "__main__":
    raise SystemExit(main())
