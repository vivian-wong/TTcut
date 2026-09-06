#!/usr/bin/env python3
"""Cut every rally-detection error case out of the source video, for eyeballing.

    .venv/bin/python scripts/export_error_clips.py \
        --pred predicted.json --gt IMG_4833_rallies_betterplay.json \
        --video IMG_4833.MOV --out artifacts/rally-review

Each clip carries a burned-in source clock and a bar showing the ground-truth span, so the
boundary being argued about is visible rather than inferred.  Clips are grouped by failure
mode: false positives, splits, merges and misses.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rally_eval import io  # noqa: E402

MIN_OVERLAP_SECONDS = 0.2
CONTEXT_SECONDS = 2.0
HEIGHT = 720


def timecode(seconds: float) -> str:
    minutes, secs = divmod(max(0.0, seconds), 60)
    return f"{int(minutes):02d}m{secs:05.2f}s"


def escape(text: str) -> str:
    """drawtext parses ':' as an option separator and '%' as an expression, so quote both."""
    return text.replace("\\", "\\\\").replace(":", r"\:").replace("'", r"\'").replace("%", r"\%")


def overlap(a, b) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def classify(pred, gt):
    """Every clip worth looking at, as (category, label, start, end, marks)."""
    per_pred = [[i for i, g in enumerate(gt) if overlap(g, p) > MIN_OVERLAP_SECONDS] for p in pred]
    per_gt = [[j for j, p in enumerate(pred) if overlap(g, p) > MIN_OVERLAP_SECONDS] for g in gt]
    cases = []
    for index, hits in enumerate(per_pred):
        if not hits:
            start, end = pred[index]
            cases.append(("false-positive", f"pred{index + 1:03d}", start, end, [(start, end)]))
    for index, hits in enumerate(per_gt):
        if len(hits) >= 2:
            start, end = gt[index]
            cases.append((
                "split", f"gt{index + 1:03d}_into{len(hits)}", start, end,
                [pred[j] for j in hits]))
    for index, hits in enumerate(per_pred):
        if len(hits) >= 2:
            start, end = pred[index]
            label = f"pred{index + 1:03d}_over_gt" + "-".join(str(i + 1) for i in hits)
            cases.append(("merge", label, start, end, [gt[i] for i in hits]))
    for index, hits in enumerate(per_gt):
        if not hits:
            start, end = gt[index]
            cases.append(("missed", f"gt{index + 1:03d}", start, end, []))
    return cases


def export(video: Path, out_dir: Path, category: str, label: str,
           start: float, end: float, marks, duration: float) -> Path:
    low = max(0.0, start - CONTEXT_SECONDS)
    high = min(duration, end + CONTEXT_SECONDS)
    folder = out_dir / category
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{label}__{timecode(start)}-{timecode(end)}.mp4"

    # A clock in source time, plus a caption naming the spans being compared.
    spans = " ".join(f"[{a:.1f} to {b:.1f}]" for a, b in marks)
    caption = escape(f"{category}  {label}  {spans}".strip())
    filters = [
        f"scale=-2:{HEIGHT}",
        (f"drawtext=text='%{{eif\\:{low:.3f}+t\\:d}}.%{{eif\\:mod((({low:.3f}+t)*100)\\,100)\\:d\\:2}}s'"
         ":x=12:y=12:fontsize=28:fontcolor=yellow:box=1:boxcolor=black@0.6:boxborderw=6"),
        (f"drawtext=text='{caption}'"
         ":x=12:y=h-42:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=6"),
    ]
    # A green bar while inside the span under review.
    for mark_start, mark_end in marks:
        filters.append(
            f"drawbox=x=0:y=0:w=iw:h=6:color=lime@0.9:t=fill:"
            f"enable='between(t,{max(0.0, mark_start - low):.3f},{max(0.0, mark_end - low):.3f})'")

    command = [
        "ffmpeg", "-hide_banner", "-v", "error", "-y",
        "-ss", f"{low:.3f}", "-i", str(video), "-t", f"{high - low:.3f}",
        "-vf", ",".join(filters),
        "-c:v", "h264_videotoolbox", "-b:v", "4M", "-an", str(target),
    ]
    subprocess.run(command, check=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pred", type=Path, required=True)
    parser.add_argument("--gt", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("artifacts/rally-review"))
    args = parser.parse_args()

    pred, _ = io.load_intervals(args.pred)
    gt, meta = io.load_intervals(args.gt)
    duration = float(meta.get("source_duration_seconds") or 1e9)
    cases = classify(pred, gt)
    print(f"{len(cases)} clips from {len(pred)} predicted vs {len(gt)} ground-truth rallies")
    for category, label, start, end, marks in cases:
        target = export(args.video, args.out, category, label, start, end, marks, duration)
        print(f"  {category:<15} {start:8.1f}-{end:<8.1f} -> {target.relative_to(args.out.parent)}")
    print(f"\nwrote to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
