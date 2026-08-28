from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pongcut.errors import NoRalliesError, PongCutError

from . import __version__
from .app import run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ttcut",
        description="Automatically extract table-tennis rally clips on macOS or Linux.",
    )
    parser.add_argument(
        "video",
        type=Path,
        nargs="?",
        help="Input MP4 or MOV video; omit it when using --gui.",
    )
    parser.add_argument(
        "--mode",
        choices=("all", "highlights"),
        default="highlights",
        help="Export every detected rally or only highlight rallies.",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        choices=(3, 5, 7),
        default=5,
        help="Highlight mode keeps rallies with more than this many bounces.",
    )
    parser.add_argument(
        "--pre-roll",
        type=float,
        default=2.5,
        metavar="SECONDS",
        help="Seconds retained before each rally group; default: 2.5.",
    )
    parser.add_argument(
        "--post-roll",
        type=float,
        default=1.0,
        metavar="SECONDS",
        help="Seconds retained after each rally group; default: 1.",
    )
    parser.add_argument(
        "--device",
        choices=("auto", "cpu", "cuda", "mps"),
        default="auto",
        help="Inference device; auto selects CUDA, Apple MPS, then CPU.",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Open the optional native desktop window instead of the terminal workflow.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.gui:
        if args.video is not None:
            print("ttcut: --gui does not take a video argument", file=sys.stderr)
            return 2
        from .gui import launch_gui

        return launch_gui()
    if args.video is None:
        print("ttcut: a video path is required unless --gui is used", file=sys.stderr)
        return 2
    try:
        result = run(
            args.video,
            mode=args.mode,
            threshold=args.threshold,
            pre_roll_seconds=args.pre_roll,
            post_roll_seconds=args.post_roll,
            device=args.device,
        )
    except NoRalliesError as exc:
        print(f"ttcut: {exc}", file=sys.stderr)
        return 2
    except (PongCutError, ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"ttcut: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("ttcut: cancelled", file=sys.stderr)
        return 130
    print(f"completed: {result.output}", flush=True)
    print(f"metadata: {result.metadata}", flush=True)
    print(f"device: {result.analysis.device}; groups: {result.segment_count}", flush=True)
    return 0

