#!/usr/bin/env python3
"""Small, local table-tennis rally cutter.

The only required user input is --video_path. BlurBall supplies ball detections;
the existing trajectory code turns them into bounce events and rally clips.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

from pongcut.errors import NoRalliesError, PongCutError

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

THRESHOLD = 1
DEFAULT_CONFIG = {
    "pre_roll_seconds": 0.5,
    "post_roll_seconds": 0.0,
}
CONFIG_PATH = Path(__file__).resolve().with_name("config.json")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find table-tennis rallies and export one MP4.",
    )
    parser.add_argument(
        "--video_path",
        required=True,
        type=Path,
        help="Input MP4 or MOV video.",
    )
    return parser


def load_config(path: str | Path = CONFIG_PATH) -> dict[str, float]:
    config_path = Path(path)
    if not config_path.is_file():
        return dict(DEFAULT_CONFIG)
    try:
        with config_path.open(encoding="utf-8") as handle:
            payload = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {config_path}: {exc.msg}.") from exc
    if not isinstance(payload, dict):
        raise ValueError("config.json must contain a JSON object.")
    unknown = set(payload) - set(DEFAULT_CONFIG)
    if unknown:
        names = ", ".join(sorted(str(name) for name in unknown))
        raise ValueError(f"config.json only supports: pre_roll_seconds, post_roll_seconds (got {names}).")

    config = dict(DEFAULT_CONFIG)
    for name in DEFAULT_CONFIG:
        if name not in payload:
            continue
        value = payload[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a non-negative number.")
        value = float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{name} must be a non-negative number.")
        config[name] = value
    return config


def output_paths(video_path: str | Path) -> tuple[Path, Path]:
    source = Path(video_path).resolve()
    return (
        source.with_name(f"{source.stem}_bettercut.mp4"),
        source.with_name(f"{source.stem}_bettercut.json"),
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config()
        from ttcut_worker.video import validate_video_path

        video_path = validate_video_path(args.video_path)
        output, metadata = output_paths(video_path)
        if output.exists():
            raise PongCutError(f"Refusing to overwrite existing output: {output}")
        if metadata.exists():
            raise PongCutError(f"Refusing to overwrite existing metadata: {metadata}")

        from pongcut.analysis import analyze
        from pongcut.export import export_segments
        from pongcut.metadata import write_metadata
        from pongcut.segments import build_segments

        print("calibration: not needed; tracking the full video frame", flush=True)
        result = analyze(video_path)
        segments = build_segments(
            result.rallies,
            THRESHOLD,
            result.duration,
            pre_roll_seconds=config["pre_roll_seconds"],
            post_roll_seconds=config["post_roll_seconds"],
        )
        exported = export_segments(
            result.video_path,
            segments,
            THRESHOLD,
            fps=result.fps,
            output_path=output,
        )
        written_metadata = write_metadata(
            result.video_path,
            result.rallies,
            THRESHOLD,
            result.duration,
            output_path=metadata,
            pre_roll_seconds=config["pre_roll_seconds"],
            post_roll_seconds=config["post_roll_seconds"],
        )
        print(f"completed: {exported}", flush=True)
        print(f"metadata: {written_metadata}", flush=True)
        return 0
    except NoRalliesError as exc:
        print(f"bettercut: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("bettercut: cancelled", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"bettercut: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
