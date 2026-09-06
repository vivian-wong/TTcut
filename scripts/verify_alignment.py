#!/usr/bin/env python3
"""Spot-check an align_betterplay.py result against the actual video pixels.

For a sample of matched frames this pulls the full-resolution top-left quarter
out of both videos and reports the mean |diff|, alongside a deliberately wrong
pairing (the source one second later) as a control.  Frames are addressed by
their exact presentation timestamps so the comparison cannot drift by a frame.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

WIDTH, HEIGHT = 960, 540
HALF_FRAME = 1 / 120


def quarter(video: Path, seconds: float) -> np.ndarray:
    raw = subprocess.run([
        "ffmpeg", "-hide_banner", "-v", "error", "-ss", f"{max(seconds - HALF_FRAME, 0):.6f}",
        "-i", str(video), "-frames:v", "1", "-vf", "crop=iw/2:ih/2:0:0",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ], capture_output=True, check=True).stdout
    return np.frombuffer(raw[:WIDTH * HEIGHT], dtype=np.uint8).reshape(HEIGHT, WIDTH).astype(np.float32)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("result")
    parser.add_argument("--samples", type=int, default=12)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    data = json.loads(Path(args.result).read_text())
    source, cut = Path(data["source"]), Path(data["cut"])
    source_fps, cut_fps = data["source_fps"], data["cut_fps"]
    rallies = data["rallies"]
    rng = np.random.default_rng(args.seed)
    picks = sorted(rng.choice(len(rallies), size=min(args.samples, len(rallies)), replace=False))

    print(f"{'rally':>6} {'src_frame':>10} {'src_t':>9} {'cut_t':>8} {'|diff|':>7} {'control':>8}")
    matched, controls = [], []
    for index in picks:
        rally = rallies[int(index)]
        middle = rally["frames"] // 2  # sample mid-rally, away from the cut boundaries
        source_frame = rally["source_start_frame"] + middle
        source_t = source_frame / source_fps
        cut_t = (rally["cut_start_frame"] + middle) / cut_fps
        a, b = quarter(source, source_t), quarter(cut, cut_t)
        diff = float(np.abs(a - b).mean())
        control = float(np.abs(quarter(source, source_t + 1.0) - b).mean())
        matched.append(diff)
        controls.append(control)
        print(f"{rally['rally']:>6} {source_frame:>10} {source_t:>9.3f} {cut_t:>8.3f} "
              f"{diff:>7.2f} {control:>8.2f}")

    print(f"\nmatched  mean {np.mean(matched):.2f}  max {np.max(matched):.2f}  (grey levels, 0-255)")
    print(f"control  mean {np.mean(controls):.2f}  min {np.min(controls):.2f}")
    ok = np.max(matched) < np.min(controls)
    print("PASS: every matched pair is closer than the worst control" if ok else "FAIL")
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
