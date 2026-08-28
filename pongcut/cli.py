from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

from . import __version__
from .errors import NoRalliesError, PongCutError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pongcut",
        description="Extract table-tennis rally clips from one video.",
    )
    parser.add_argument("video", type=Path, help="MP4 or MOV input video.")
    parser.add_argument(
        "threshold",
        type=int,
        nargs="?",
        choices=(1, 3, 5, 7),
        default=1,
        help="Keep rallies with more than this many bounces; default: 1.",
    )
    parser.add_argument(
        "--device",
        choices=("auto", "cpu", "cuda", "mps"),
        default="auto",
        help="Inference device; auto selects CUDA, Apple MPS, then CPU.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        from .assets import verify_models

        verify_models()
        from .analysis import analyze
        from .export import export_segments
        from .metadata import metadata_path, write_metadata
        from .segments import build_segments

        result = analyze(args.video, device=args.device)
        segments = build_segments(result.rallies, args.threshold, result.duration)
        metadata_output = metadata_path(result.video_path, args.threshold)
        if metadata_output.exists():
            raise PongCutError(f"Refusing to overwrite existing metadata: {metadata_output}")
        output = export_segments(result.video_path, segments, args.threshold, fps=result.fps)
        metadata = write_metadata(
            result.video_path,
            result.rallies,
            args.threshold,
            result.duration,
        )
        print(f"completed: {output}", flush=True)
        print(f"metadata: {metadata}", flush=True)
        return 0
    except NoRalliesError as exc:
        print(f"pongcut: {exc}", file=sys.stderr)
        return 2
    except PongCutError as exc:
        print(f"pongcut: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("pongcut: cancelled", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"pongcut: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
