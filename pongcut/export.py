from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Sequence

from .errors import PongCutError
from .segments import ClipSegment
from ttcut_worker.video import probe_video


def _ffmpeg_executable() -> str:
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        return get_ffmpeg_exe()
    except Exception:
        fallback = shutil.which("ffmpeg")
        if fallback:
            return fallback
        raise PongCutError("The bundled FFmpeg executable is unavailable.")


def _has_audio(ffmpeg: str, video_path: Path) -> bool:
    completed = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(video_path),
            "-t",
            "0.1",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return bool(re.search(r"\bAudio:", completed.stderr))


def build_filter_graph(
    segments: Sequence[ClipSegment],
    has_audio: bool,
) -> tuple[str, tuple[str, ...]]:
    if not segments:
        raise ValueError("At least one output segment is required.")
    if len(segments) == 1:
        segment = segments[0]
        parts = [
            (
                f"[0:v:0]trim=start={segment.start:.6f}:end={segment.end:.6f},"
                "setpts=PTS-STARTPTS[vout]"
            ),
        ]
        maps = ["-map", "[vout]"]
        if has_audio:
            parts.append(
                (
                    f"[0:a:0]atrim=start={segment.start:.6f}:end={segment.end:.6f},"
                    "asetpts=PTS-STARTPTS[aout]"
                ),
            )
            maps.extend(["-map", "[aout]"])
        return ";".join(parts), tuple(maps)

    video_labels = "".join(f"[vsrc{index}]" for index in range(len(segments)))
    parts = [f"[0:v:0]split={len(segments)}{video_labels}"]
    input_labels: list[str] = []
    if has_audio:
        audio_labels = "".join(f"[asrc{index}]" for index in range(len(segments)))
        parts.append(f"[0:a:0]asplit={len(segments)}{audio_labels}")
    for index, segment in enumerate(segments):
        parts.append(
            (
                f"[vsrc{index}]trim=start={segment.start:.6f}:end={segment.end:.6f},"
                f"setpts=PTS-STARTPTS[v{index}]"
            ),
        )
        input_labels.append(f"[v{index}]")
        if has_audio:
            parts.append(
                (
                    f"[asrc{index}]atrim=start={segment.start:.6f}:end={segment.end:.6f},"
                    f"asetpts=PTS-STARTPTS[a{index}]"
                ),
            )
            input_labels.append(f"[a{index}]")
    concat_inputs = "".join(input_labels)
    concat_outputs = "[vout][aout]" if has_audio else "[vout]"
    parts.append(
        f"{concat_inputs}concat=n={len(segments)}:v=1:a={1 if has_audio else 0}{concat_outputs}",
    )
    maps = ["-map", "[vout]"]
    if has_audio:
        maps.extend(["-map", "[aout]"])
    return ";".join(parts), tuple(maps)


def _output_path(video_path: Path, threshold: int) -> Path:
    return video_path.with_name(f"{video_path.stem}_ttcut_gt{threshold}.mp4")


def _fps_argument(fps: float | None) -> str:
    if fps is None or not math.isfinite(float(fps)) or float(fps) <= 0:
        raise PongCutError("The input video frame rate could not be determined.")
    rate = Fraction(float(fps)).limit_denominator(1001)
    return f"{rate.numerator}/{rate.denominator}" if rate.denominator != 1 else str(rate.numerator)


def export_segments(
    video_path: str | Path,
    segments: Sequence[ClipSegment],
    threshold: int,
    *,
    fps: float | None = None,
    output_path: str | Path | None = None,
) -> Path:
    source = Path(video_path).resolve()
    output = Path(output_path).resolve() if output_path else _output_path(source, threshold)
    if output == source:
        raise PongCutError("The output path must be different from the input video.")
    if output.exists():
        raise PongCutError(f"Refusing to overwrite existing output: {output}")
    if not output.parent.is_dir():
        raise PongCutError(f"The output directory does not exist: {output.parent}")

    ffmpeg = _ffmpeg_executable()
    if fps is None:
        fps = probe_video(source).fps
    has_audio = _has_audio(ffmpeg, source)
    graph, maps = build_filter_graph(segments, has_audio)
    file_descriptor, partial_name = tempfile.mkstemp(
        prefix=".pongcut-",
        suffix=".mp4",
        dir=output.parent,
    )
    os.close(file_descriptor)
    partial = Path(partial_name)
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-filter_complex",
        graph,
        *maps,
        "-map_metadata",
        "0",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-r",
        _fps_argument(fps),
    ]
    if has_audio:
        command.extend(["-c:a", "aac", "-b:a", "192k", "-shortest"])
    command.extend(["-movflags", "+faststart", str(partial)])
    print("exporting: encoding MP4", flush=True)
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        if completed.returncode != 0:
            details = completed.stderr.strip().splitlines()
            tail = "\n".join(details[-8:])
            raise PongCutError(f"FFmpeg export failed:\n{tail}")
        os.replace(partial, output)
        return output
    finally:
        if partial.exists():
            partial.unlink()
