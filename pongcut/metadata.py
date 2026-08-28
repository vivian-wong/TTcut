from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path
from typing import Sequence

from ttcut_worker.types import RallySummary

from .errors import NoRalliesError, PongCutError
from .segments import (
    POST_ROLL_SECONDS,
    PRE_ROLL_SECONDS,
    select_rallies,
)


def metadata_path(video_path: str | Path, threshold: int) -> Path:
    source = Path(video_path)
    return source.with_name(f"{source.stem}_ttcut_gt{threshold}.json")


def _timestamp(seconds: float) -> str:
    total_milliseconds = max(0, round(float(seconds) * 1000))
    hours, remainder = divmod(total_milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1_000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{milliseconds:03d}"


def build_metadata(
    video_path: str | Path,
    rallies: Sequence[RallySummary],
    threshold: int,
    video_duration: float,
    *,
    pre_roll_seconds: float = PRE_ROLL_SECONDS,
    post_roll_seconds: float = POST_ROLL_SECONDS,
    mode: str = "highlights",
    final_rally_tail_seconds: float = 0.0,
    device: str | None = None,
) -> dict:
    selected = select_rallies(rallies, threshold, mode=mode)
    if not selected:
        if mode == "all":
            raise NoRalliesError("No valid rallies were detected.")
        raise NoRalliesError(f"No rallies found with more than {threshold} bounces.")
    if video_duration <= 0:
        raise ValueError("Video duration must be positive.")
    pre_roll_seconds = float(pre_roll_seconds)
    post_roll_seconds = float(post_roll_seconds)
    final_rally_tail_seconds = float(final_rally_tail_seconds)
    if (
        not math.isfinite(pre_roll_seconds)
        or not math.isfinite(post_roll_seconds)
        or not math.isfinite(final_rally_tail_seconds)
        or pre_roll_seconds < 0
        or post_roll_seconds < 0
        or final_rally_tail_seconds < 0
    ):
        raise ValueError("Roll and tail seconds must be non-negative.")

    records = []
    for number, rally in enumerate(selected, start=1):
        clip_start = max(0.0, float(rally.start_time) - pre_roll_seconds)
        clip_end = min(
            float(video_duration),
            float(rally.end_time) + final_rally_tail_seconds + post_roll_seconds,
        )
        before_seconds = max(0.0, float(rally.start_time) - clip_start)
        after_seconds = max(0.0, clip_end - float(rally.end_time))
        records.append({
            "rally": number,
            "bounce_count": int(rally.bounce_count),
            "rally_start_seconds": float(rally.start_time),
            "rally_end_seconds": float(rally.end_time),
            "rally_start": _timestamp(rally.start_time),
            "rally_end": _timestamp(rally.end_time),
            "clip_start_seconds": clip_start,
            "clip_end_seconds": clip_end,
            "clip_start": _timestamp(clip_start),
            "clip_end": _timestamp(clip_end),
            "before_seconds": before_seconds,
            "after_seconds": after_seconds,
        })

    source = Path(video_path)
    return {
        "source": source.name,
        "threshold": threshold,
        "mode": mode,
        "pre_roll_seconds": pre_roll_seconds,
        "post_roll_seconds": post_roll_seconds,
        "final_rally_tail_seconds": final_rally_tail_seconds,
        **({"device": device} if device is not None else {}),
        "rallies": records,
    }


def write_metadata(
    video_path: str | Path,
    rallies: Sequence[RallySummary],
    threshold: int,
    video_duration: float,
    *,
    output_path: str | Path | None = None,
    pre_roll_seconds: float = PRE_ROLL_SECONDS,
    post_roll_seconds: float = POST_ROLL_SECONDS,
    mode: str = "highlights",
    final_rally_tail_seconds: float = 0.0,
    device: str | None = None,
) -> Path:
    output = Path(output_path).resolve() if output_path else metadata_path(video_path, threshold).resolve()
    if output.exists():
        raise PongCutError(f"Refusing to overwrite existing metadata: {output}")
    payload = build_metadata(
        video_path,
        rallies,
        threshold,
        video_duration,
        pre_roll_seconds=pre_roll_seconds,
        post_roll_seconds=post_roll_seconds,
        mode=mode,
        final_rally_tail_seconds=final_rally_tail_seconds,
        device=device,
    )
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".pongcut-",
        suffix=".json",
        dir=output.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, output)
        return output
    finally:
        if temporary.exists():
            temporary.unlink()
