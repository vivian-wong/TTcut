#!/usr/bin/env python3
"""Fingerprint videos so a BetterPlay cut can be aligned back to its source.

BetterPlay watermarks the bottom-right corner, so only the top-left quarter of
each frame is used; that quarter is otherwise pixel-identical to the source
apart from re-encode noise (measured: mean |diff| of 1.2/255, against 20/255
between unrelated frames).

Run on macOS, where VideoToolbox decodes HEVC in hardware:

    .venv/bin/python scripts/fingerprint_for_alignment.py IMG_4833.MOV betterplay.mp4

Writes <name>.fp32 beside each video (float32 is not used; the payload is uint8
plus a small JSON header in <name>.fp.json). Roughly 56 MB for a 27-minute
1080p60 source. The alignment itself is done separately from these files.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

GRID_WIDTH = 32
GRID_HEIGHT = 18
CROP = "crop=iw/2:ih/2:0:0"


def probe(path: Path) -> dict:
    out = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames",
        "-show_entries", "format=duration", "-of", "json", str(path),
    ], capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    stream = data["streams"][0]
    num, den = (float(v) for v in stream["avg_frame_rate"].split("/"))
    return {
        "width": int(stream["width"]), "height": int(stream["height"]),
        "fps": num / den, "nb_frames": int(stream.get("nb_frames") or 0) or None,
        "duration_seconds": float(data["format"]["duration"]),
    }


def fingerprint(path: Path, out_path: Path, hwaccel: bool) -> tuple[int, float]:
    filters = f"{CROP},scale={GRID_WIDTH}:{GRID_HEIGHT}:flags=area,format=gray"
    command = ["ffmpeg", "-hide_banner", "-v", "error"]
    if hwaccel:
        command += ["-hwaccel", "videotoolbox"]
    command += [
        "-i", str(path), "-an", "-sn", "-dn",
        "-vf", filters, "-f", "rawvideo", "-pix_fmt", "gray", "-y", str(out_path),
    ]
    started = time.perf_counter()
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[-2000:] or "ffmpeg failed")
    elapsed = time.perf_counter() - started
    frames = out_path.stat().st_size // (GRID_WIDTH * GRID_HEIGHT)
    return frames, elapsed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("videos", nargs="+")
    parser.add_argument("--no-hwaccel", action="store_true")
    args = parser.parse_args()

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("ffmpeg and ffprobe must be on PATH (brew install ffmpeg).", file=sys.stderr)
        return 2

    for name in args.videos:
        path = Path(name).resolve()
        if not path.is_file():
            print(f"missing: {path}", file=sys.stderr)
            return 2
        meta = probe(path)
        out_path = path.with_suffix(path.suffix + ".fp")
        print(f"{path.name}: {meta['width']}x{meta['height']} "
              f"{meta['fps']:.4f} fps, {meta['duration_seconds']:.1f}s", flush=True)
        for hwaccel in ([] if args.no_hwaccel else [True]) + [False]:
            try:
                frames, elapsed = fingerprint(path, out_path, hwaccel)
            except RuntimeError as error:
                print(f"  {'videotoolbox' if hwaccel else 'software'} decode failed: {error}", flush=True)
                continue
            print(f"  {frames} frames in {elapsed:.1f}s "
                  f"({frames / elapsed:.0f} fps, {'videotoolbox' if hwaccel else 'software'}) -> {out_path.name}",
                  flush=True)
            out_path.with_suffix(".fp.json").write_text(json.dumps({
                "video": path.name, "grid": [GRID_WIDTH, GRID_HEIGHT], "crop": CROP,
                "frames": frames, "decode_seconds": round(elapsed, 2),
                "hwaccel": "videotoolbox" if hwaccel else "software", **meta,
            }, indent=2))
            break
        else:
            return 2
    print("\nDone. Both .fp files are ready for alignment.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
