#!/usr/bin/env python3
"""Burn the reconstructed score onto the cut video.

    .venv/bin/python scripts/render_scoreboard.py \
        --score artifacts/match/score.json --clips IMG_4833_rallies_betterplay.json \
        --video betterplay.mp4 --out artifacts/match/betterplay_scored.mp4

The overlay is generated as an ASS subtitle track rather than a chain of 107 `drawtext`
filters: timing, positioning and styling all come for free, and the .ass file is readable, so
a wrong call can be found and fixed without re-deriving anything.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

# Screen geometry, measured from the calibration: table x increases left to right, so the
# 'near' half of the table (table_x < 137) is the LEFT of frame and 'far' is the RIGHT.
SIDE_ON_SCREEN = {"near": "left", "far": "right"}
SIDE_ALIGNMENT = {"near": 4, "far": 6}     # ASS \an4 = middle-left, \an6 = middle-right
WINNER_FLASH_SECONDS = 1.2

HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Board,DejaVu Sans,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0000000,-1,0,0,0,100,100,0,0,3,4,0,7,40,40,36,1
Style: Small,DejaVu Sans,32,&H00D0D0D0,&H00FFFFFF,&H00000000,&HB0000000,0,0,0,0,100,100,0,0,3,4,0,7,40,40,36,1
Style: Serve,DejaVu Sans,40,&H0000E5FF,&H00FFFFFF,&H00000000,&HB0000000,-1,0,0,0,100,100,0,0,3,4,0,5,40,40,40,1
Style: Flash,DejaVu Sans,54,&H0000FF7F,&H00FFFFFF,&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,5,0,8,40,40,60,1
Style: Let,DejaVu Sans,50,&H000090FF,&H00FFFFFF,&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,5,0,8,40,40,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def stamp(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"


def dialogue(start: float, end: float, style: str, text: str, layer: int = 0) -> str:
    return f"Dialogue: {layer},{stamp(start)},{stamp(end)},{style},,0,0,0,,{text}\n"


def build(score: dict, cut_times: list[tuple[float, float]], labels: tuple[str, str]) -> str:
    a_label, b_label = labels
    games = score["games"]
    lines = [HEADER]
    for record, (start, end) in zip(score["clips"], cut_times):
        game = record["game"]
        if record["is_let"]:
            lines.append(dialogue(start, end, "Board",
                                  f"GAME {game}   {a_label} {record['score'][0]} - "
                                  f"{record['score'][1]} {b_label}"))
            lines.append(dialogue(start, end, "Let", "LET - serve replayed, no point"))
            continue

        a_points, b_points = record["score_before"]
        won_a, won_b = record["games_won"]
        server = record["server_side_name"]
        server_label = a_label if record["server_is_a"] else b_label
        total = sum(x + y for x, y in games)
        lines.append(dialogue(
            start, end, "Board",
            f"GAME {game}   {a_label} {a_points} - {b_points} {b_label}"
            f"\\N{{\\fs32}}games {won_a} - {won_b}     point {record['point']}/{total}"
            f"\\N{{\\fs30}}serving {server_label} ({SIDE_ON_SCREEN[server]})"
            f"     {a_label} is {SIDE_ON_SCREEN[record['a_side_name']]}"))
        lines.append(dialogue(
            start, end, "Serve", f"{{\\an{SIDE_ALIGNMENT[server]}}}SERVE"))
        # the point's outcome, shown as it is decided
        winner_label = a_label if record["winner_is_a"] else b_label
        lines.append(dialogue(
            max(start, end - WINNER_FLASH_SECONDS), end, "Flash",
            f"point {winner_label}   ->   "
            f"{record['score'][0]} - {record['score'][1]}"))
    return "".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--clips", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels", default="A,B", help="player names, in the recorded score order")
    parser.add_argument("--ass-only", action="store_true")
    args = parser.parse_args()

    score = json.loads(args.score.read_text())
    clips = json.loads(args.clips.read_text())["rallies"]
    cut_times = [(c["cut_start_seconds"], c["cut_end_seconds"]) for c in clips]
    if len(cut_times) != len(score["clips"]):
        raise SystemExit(f"{len(cut_times)} clip times but {len(score['clips'])} scored clips")

    labels = tuple(part.strip() for part in args.labels.split(","))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    ass_path = args.out.with_suffix(".ass")
    ass_path.write_text(build(score, cut_times, labels))
    print(f"wrote {ass_path} ({ass_path.stat().st_size / 1024:.0f} KB)")
    if args.ass_only:
        return 0

    command = [
        "ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(args.video),
        "-vf", f"subtitles={ass_path}",
        "-c:v", "h264_videotoolbox", "-b:v", "8M", "-c:a", "copy", str(args.out),
    ]
    subprocess.run(command, check=True)
    print(f"wrote {args.out} ({args.out.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
