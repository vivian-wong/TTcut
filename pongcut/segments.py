from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from ttcut_worker.types import RallySummary

from .errors import NoRalliesError


RALLY_MERGE_GAP_SECONDS = 5.0
FINAL_RALLY_TAIL_SECONDS = 1.0
PRE_ROLL_SECONDS = 0.5
POST_ROLL_SECONDS = 0.0


@dataclass(frozen=True)
class ClipSegment:
    start: float
    end: float
    rally_count: int


def _roll_seconds(value: float, name: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(f"{name} must be finite and non-negative.")
    return seconds


def select_rallies(
    rallies: Sequence[RallySummary],
    threshold: int,
    *,
    mode: str = "highlights",
) -> tuple[RallySummary, ...]:
    if mode not in {"all", "highlights"}:
        raise ValueError("Mode must be all or highlights.")
    if mode == "highlights" and threshold not in {1, 3, 5, 7}:
        raise ValueError("Threshold must be 1, 3, 5, or 7.")
    return tuple(sorted(
        (
            rally for rally in rallies
            if (mode == "all" or rally.bounce_count > threshold)
            and rally.end_time > rally.start_time
        ),
        key=lambda rally: (rally.start_time, rally.end_time),
    ))


def build_segments(
    rallies: Sequence[RallySummary],
    threshold: int | None,
    video_duration: float,
    *,
    pre_roll_seconds: float = PRE_ROLL_SECONDS,
    post_roll_seconds: float = POST_ROLL_SECONDS,
    mode: str = "highlights",
    final_rally_tail_seconds: float = 0.0,
) -> tuple[ClipSegment, ...]:
    if mode not in {"all", "highlights"}:
        raise ValueError("Mode must be all or highlights.")
    if mode == "highlights" and threshold not in {1, 3, 5, 7}:
        raise ValueError("Threshold must be 1, 3, 5, or 7.")
    if video_duration <= 0:
        raise ValueError("Video duration must be positive.")
    pre_roll_seconds = _roll_seconds(pre_roll_seconds, "pre_roll_seconds")
    post_roll_seconds = _roll_seconds(post_roll_seconds, "post_roll_seconds")
    final_rally_tail_seconds = _roll_seconds(
        final_rally_tail_seconds,
        "final_rally_tail_seconds",
    )

    selected = select_rallies(
        rallies,
        1 if threshold is None else threshold,
        mode=mode,
    )
    if not selected:
        if mode == "all":
            raise NoRalliesError("No valid rallies were detected.")
        raise NoRalliesError(f"No rallies found with more than {threshold} bounces.")

    raw: list[list[float | int]] = []
    for rally in selected:
        current = raw[-1] if raw else None
        if current is not None and rally.start_time - float(current[1]) < RALLY_MERGE_GAP_SECONDS:
            current[1] = max(float(current[1]), rally.end_time)
            current[2] = int(current[2]) + 1
        else:
            raw.append([rally.start_time, rally.end_time, 1])

    segments: list[ClipSegment] = []
    for raw_start, raw_end, rally_count in raw:
        start = max(0.0, float(raw_start) - pre_roll_seconds)
        end = min(
            video_duration,
            float(raw_end) + final_rally_tail_seconds + post_roll_seconds,
        )
        if end <= start:
            continue
        if segments and start <= segments[-1].end:
            previous = segments[-1]
            segments[-1] = ClipSegment(
                previous.start,
                max(previous.end, end),
                previous.rally_count + int(rally_count),
            )
        else:
            segments.append(ClipSegment(start, end, int(rally_count)))

    if not segments:
        raise NoRalliesError("The selected rallies produced no usable video segments.")
    return tuple(segments)
