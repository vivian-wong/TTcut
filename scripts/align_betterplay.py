#!/usr/bin/env python3
"""Recover rally ground truth for the source video from a BetterPlay AI cut.

BetterPlay keeps only rallies and stamps a watermark on the bottom-right, so the
top-left quarter of every kept frame is still pixel-identical to the source (up
to re-encode noise).  Fingerprints from ``fingerprint_for_alignment.py`` are
32x18 grey thumbnails of that quarter; this script walks the cut frame by frame,
locks each frame onto the source frame it came from, and keeps every run that
stays locked for at least ``--min-seconds``.

    .venv/bin/python scripts/align_betterplay.py \
        --source IMG_4833.MOV --cut betterplay.mp4 --out rallies.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

GRID = 32 * 18
PROBE = 90  # frames of lock-on required before a candidate is trusted


def load_fp(video: Path) -> np.ndarray:
    raw = np.fromfile(video.with_suffix(video.suffix + ".fp"), dtype=np.uint8)
    if raw.size % GRID:
        raise SystemExit(f"{video.name}: fingerprint is not a whole number of frames")
    return raw.reshape(-1, GRID).astype(np.float32)


def frame_rate(video: Path) -> tuple[float, float]:
    """The constant frame rate ffmpeg decodes this file onto, and its duration.

    The source is very slightly variable (59.971 fps average, a few hundred short
    gaps), but ffmpeg resamples it onto the container's nominal rate when writing
    the fingerprint, inserting a frame wherever the source skipped one.  So a
    fingerprint index k is at k/fps seconds -- using the packet timestamps
    instead would drift by the length of those gaps (0.74s by the end of
    IMG_4833.MOV), which is more than a whole rally boundary is worth.
    """
    out = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=r_frame_rate", "-show_entries", "format=duration",
        "-of", "json", str(video),
    ], capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    num, den = (float(v) for v in data["streams"][0]["r_frame_rate"].split("/"))
    return num / den, float(data["format"]["duration"])


def timecode(seconds: float) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours):02d}:{int(minutes):02d}:{secs:06.3f}"


def run_length(source: np.ndarray, cut: np.ndarray, i: int, j: int, tol: float,
               limit: int | None = None) -> int:
    """How many frames stay matched starting from cut[i] against source[j].

    ``limit`` caps the probe so candidate ranking stays cheap; the winner is
    then re-measured without one.
    """
    span = min(len(cut) - i, len(source) - j)
    if limit is not None:
        span = min(span, limit)
    distance = np.abs(source[j:j + span] - cut[i:i + span]).mean(axis=1)
    broken = np.flatnonzero(distance > tol)
    return int(broken[0]) if broken.size else span


def align(source: np.ndarray, cut: np.ndarray, tol: float, candidates: int,
          min_frames: int) -> list[dict]:
    segments: list[dict] = []
    i = 0
    floor = 0  # BetterPlay preserves order, so never search behind the last match
    while i < len(cut):
        distance = np.abs(source[floor:] - cut[i]).mean(axis=1)
        order = np.argsort(distance)[:candidates]
        best_j, best_len = -1, 0
        for offset in order:
            if distance[offset] > tol:
                break
            j = int(offset) + floor
            length = run_length(source, cut, i, j, tol, limit=PROBE)
            if length > best_len:
                best_j, best_len = j, length
            if best_len >= PROBE:
                break  # a candidate that holds this long is the real one
        if best_j >= 0:
            best_len = run_length(source, cut, i, best_j, tol)
        if best_len < 1:
            i += 1  # transition frame BetterPlay generated itself; skip it
            continue
        segments.append({"cut_start": i, "source_start": best_j, "frames": best_len})
        i += best_len
        floor = best_j + best_len
    return merge(segments, min_frames)


def merge(segments: list[dict], min_frames: int) -> list[dict]:
    """Join runs split by a dropped source frame, then drop anything too short."""
    merged: list[dict] = []
    for segment in segments:
        if merged:
            last = merged[-1]
            cut_gap = segment["cut_start"] - (last["cut_start"] + last["frames"])
            source_gap = segment["source_start"] - (last["source_start"] + last["frames"])
            if cut_gap <= 2 and 0 <= source_gap <= 2:
                last["frames"] = segment["cut_start"] + segment["frames"] - last["cut_start"]
                continue
        merged.append(dict(segment))
    return [s for s in merged if s["frames"] >= min_frames]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--cut", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tol", type=float, default=6.0,
                        help="max mean |diff| per pixel (0-255) for a frame to count as matched")
    parser.add_argument("--candidates", type=int, default=64)
    parser.add_argument("--min-seconds", type=float, default=1.0)
    args = parser.parse_args()

    source_path, cut_path = Path(args.source), Path(args.cut)
    source, cut = load_fp(source_path), load_fp(cut_path)
    source_fps, source_duration = frame_rate(source_path)
    cut_fps, cut_duration = frame_rate(cut_path)
    for path, fps, duration, fingerprint in (
            (source_path, source_fps, source_duration, source),
            (cut_path, cut_fps, cut_duration, cut)):
        drift = abs(len(fingerprint) / fps - duration)
        if drift > 1.0:
            raise SystemExit(f"{path.name}: {len(fingerprint)} fingerprint frames at {fps} fps "
                             f"is {drift:.1f}s off the {duration:.1f}s container duration")
    min_frames = max(1, round(args.min_seconds * cut_fps))
    print(f"source {len(source)} frames at {source_fps:g} fps, "
          f"cut {len(cut)} frames at {cut_fps:g} fps, min run {min_frames} frames", flush=True)

    segments = align(source, cut, args.tol, args.candidates, min_frames)

    rallies = []
    matched = 0
    for index, segment in enumerate(segments, start=1):
        start, frames = segment["source_start"], segment["frames"]
        end = start + frames
        cut_start = segment["cut_start"]
        matched += frames
        rallies.append({
            "rally": index,
            "rally_start_seconds": round(start / source_fps, 3),
            "rally_end_seconds": round(end / source_fps, 3),
            "rally_start": timecode(start / source_fps),
            "rally_end": timecode(end / source_fps),
            "duration_seconds": round(frames / source_fps, 3),
            "source_start_frame": start,
            "source_end_frame": end,
            "cut_start_seconds": round(cut_start / cut_fps, 3),
            "cut_end_seconds": round((cut_start + frames) / cut_fps, 3),
            "cut_start_frame": cut_start,
            "frames": frames,
        })

    payload = {
        "source": source_path.name,
        "cut": cut_path.name,
        "method": ("BetterPlay AI cut aligned back to the source by fingerprinting the top-left "
                   "quarter of every frame (32x18 grey); the watermarked bottom-right is ignored. "
                   f"A run counts as a rally when it stays matched (mean |diff| <= {args.tol}/255) "
                   f"for at least {args.min_seconds}s."),
        "tolerance_mean_abs_diff": args.tol,
        "min_seconds": args.min_seconds,
        "source_fps": source_fps,
        "cut_fps": cut_fps,
        "source_duration_seconds": round(source_duration, 3),
        "cut_duration_seconds": round(cut_duration, 3),
        "rally_count": len(rallies),
        "kept_seconds": round(sum(r["duration_seconds"] for r in rallies), 3),
        "cut_frames_matched": matched,
        "cut_frames_total": len(cut),
        "rallies": rallies,
    }
    Path(args.out).write_text(json.dumps(payload, indent=2) + "\n")
    print(f"{len(rallies)} rallies, {payload['kept_seconds']:.1f}s kept, "
          f"{matched}/{len(cut)} cut frames matched -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
