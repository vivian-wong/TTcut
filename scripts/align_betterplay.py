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
CONTINUATION_FRAMES = 5  # a match this close after the last run continues it
MONOTONIC_MERGE_FRAMES = 13  # under IMG_4833's shortest real gap between rallies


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
          min_frames: int, earliest: bool = False) -> list[dict]:
    """With ``earliest``, candidates are tried in source order instead of by distance.

    From a static tripod the idle stretches between points are near-identical frames, so the
    nearest fingerprint can be one far ahead in the source; locking onto it moves ``floor``
    past every rally in between, and they are never searched again. BetterPlay keeps the
    source order, so the first position that holds for PROBE frames is the real one.
    """
    segments: list[dict] = []
    i = 0
    floor = 0  # BetterPlay preserves order, so never search behind the last match
    while i < len(cut):
        distance = np.abs(source[floor:] - cut[i]).mean(axis=1)
        if earliest:
            order = np.flatnonzero(distance <= tol)
        else:
            order = np.argsort(distance)[:candidates]
        best_j, best_len = -1, 0
        for offset in order:
            if distance[offset] > tol:
                break
            j = int(offset) + floor
            length = run_length(source, cut, i, j, tol, limit=PROBE)
            if earliest and offset <= CONTINUATION_FRAMES and length >= 1:
                # The previous run broke on a noisy frame mid-rally. Its continuation can be
                # too short to reach PROBE before BetterPlay's next cut, and would otherwise
                # lose to an idle frame far ahead that merely looks the same.
                best_j, best_len = j, length
                break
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


def align_monotonic(source: np.ndarray, cut: np.ndarray, tol: float, min_frames: int,
                    step: int = 3, per_frame: int = 400) -> list[dict]:
    """Global alignment: the in-order set of constant-offset runs that covers the most frames.

    The greedy ``align`` commits to one match at a time and never looks back, which fails on
    static-camera footage where BetterPlay also blends the first frames of each clip: the
    true continuation cannot hold PROBE frames, and an idle frame far ahead that merely looks
    the same wins. Here every sampled cut frame lists all its matches, runs of matches at a
    constant source offset become candidate segments, and a dynamic program picks the chain
    that increases in both cut and source time.
    """
    sampled = np.arange(0, len(cut), step)
    source_norm = (source ** 2).sum(axis=1)
    # RMS rather than mean |diff| so the full distance matrix is one matrix product.
    rms_tol = tol * 1.25
    offsets_at: list[np.ndarray] = []
    for chunk in np.array_split(sampled, max(1, len(sampled) // 256)):
        block = cut[chunk]
        squared = (block ** 2).sum(axis=1)[:, None] + source_norm[None, :] - 2.0 * block @ source.T
        rms = np.sqrt(np.maximum(squared, 0.0) / source.shape[1])
        for row, index in zip(rms, chunk):
            hits = np.flatnonzero(row <= rms_tol)
            if hits.size > per_frame:
                hits = hits[np.argsort(row[hits])[:per_frame]]
            offsets_at.append(hits - index)

    # constant-offset runs across consecutive samples, tolerating +-2 frames of drift
    segments = []
    active: dict[int, list] = {}          # offset -> [first sample, last sample, offset]
    for position, offsets in enumerate(offsets_at):
        continuing: dict[int, list] = {}
        for offset in offsets.tolist():
            match = next((key for key in (offset, offset - 1, offset + 1, offset - 2, offset + 2)
                          if key in active), None)
            if match is not None:
                run = active.pop(match)
                run[1], run[2] = position, offset
                continuing[offset] = run
            elif offset not in continuing:
                continuing[offset] = [position, position, offset]
        segments.extend(active.values())
        active = continuing
    segments.extend(active.values())

    minimum_samples = max(2, min_frames // step)
    candidates = sorted(
        ({"cut_start": int(sampled[a]), "cut_end": int(sampled[b]) + step, "offset": o}
         for a, b, o in segments if b - a + 1 >= minimum_samples),
        key=lambda s: s["cut_start"])
    if not candidates:
        return []
    starts = np.array([s["cut_start"] for s in candidates])
    ends = np.array([s["cut_end"] for s in candidates])
    source_starts = starts + np.array([s["offset"] for s in candidates])
    source_ends = ends + np.array([s["offset"] for s in candidates])
    score = np.zeros(len(candidates))
    back = np.full(len(candidates), -1)
    for k in range(len(candidates)):
        earlier = np.flatnonzero((ends[:k] <= starts[k]) & (source_ends[:k] <= source_starts[k]))
        best = earlier[np.argmax(score[earlier])] if earlier.size else -1
        score[k] = (ends[k] - starts[k]) + (score[best] if best >= 0 else 0.0)
        back[k] = best
    chain = []
    k = int(np.argmax(score))
    while k >= 0:
        chain.append(candidates[k])
        k = int(back[k])
    chain.reverse()

    # refine each run to single-frame boundaries with the exact mean |diff| test
    refined = []
    lower_cut = 0
    for index, segment in enumerate(chain):
        offset = segment["offset"]
        upper_cut = chain[index + 1]["cut_start"] if index + 1 < len(chain) else len(cut)

        def matches(i: int) -> bool:
            j = i + offset
            return (0 <= j < len(source)
                    and float(np.abs(source[j] - cut[i]).mean()) <= tol)

        start = segment["cut_start"]
        while start - 1 >= lower_cut and matches(start - 1):
            start -= 1
        end = min(segment["cut_end"], upper_cut)
        while end < upper_cut and matches(end):
            end += 1
        while end > start and not matches(end - 1):
            end -= 1
        if end > start:
            refined.append({"cut_start": start, "source_start": start + offset,
                            "frames": end - start})
            lower_cut = end
    # Fragments of one clip differ by a few frames of offset jitter; a real clip boundary skips
    # the dead time between points, which is never under half a second (IMG_4833's shortest
    # gap between two rallies is 0.48 s = 14 frames).
    return merge(refined, min_frames, max_gap=MONOTONIC_MERGE_FRAMES)


def merge(segments: list[dict], min_frames: int, max_gap: int = 2) -> list[dict]:
    """Join runs split by a dropped source frame, then drop anything too short."""
    merged: list[dict] = []
    for segment in segments:
        if merged:
            last = merged[-1]
            cut_gap = segment["cut_start"] - (last["cut_start"] + last["frames"])
            source_gap = segment["source_start"] - (last["source_start"] + last["frames"])
            if cut_gap <= max_gap and 0 <= source_gap <= max_gap:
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
    parser.add_argument("--earliest", action="store_true",
                        help="take the first source position that holds, not the nearest; "
                             "needed for static-camera footage")
    parser.add_argument("--monotonic", action="store_true",
                        help="global in-order alignment instead of greedy matching; for "
                             "static-camera footage where the greedy search jumps ahead")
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

    if args.monotonic:
        segments = align_monotonic(source, cut, args.tol, min_frames)
    else:
        segments = align(source, cut, args.tol, args.candidates, min_frames, args.earliest)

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
