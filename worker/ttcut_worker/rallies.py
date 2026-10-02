from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from .calibration import TableCalibration
from .pose import PoseSignals
from .rally_features import rally_features
from .rally_params import (
    DEFAULT_RALLY_PARAMS,
    LEGACY_RALLY_MAX_GAP_SECONDS,
    RallyParams,
)
from .blurball_bounce import TABLE_LENGTH_MARGIN_CM, TABLE_WIDTH_MARGIN_CM
from .calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM
from .rally_segmenter import logits, segment
from .table_geometry import NetGeometry
from .types import RallySummary, TrajectoryPoint

# Kept for callers that still import it; the segmenter proper does not use a gap threshold.
RALLY_MAX_GAP_SECONDS = LEGACY_RALLY_MAX_GAP_SECONDS


def group_rallies(
    bounce_frames: Sequence[int],
    points: Sequence[TrajectoryPoint],
    maximum_gap_seconds: float = RALLY_MAX_GAP_SECONDS,
    *,
    calibration: TableCalibration | None = None,
    net_geometry: NetGeometry | None = None,
    params: RallyParams = DEFAULT_RALLY_PARAMS,
    duration_seconds: float | None = None,
    pose: PoseSignals | None = None,
) -> tuple[RallySummary, ...]:
    """Group a trajectory into rallies.

    `pose` is required exactly when `params` was fitted with pose features.

    With a calibration and a resolved net line this segments on where the ball actually is:
    a rally is a stretch where the ball keeps crossing the net, which is what separates play
    from a player idly bouncing the ball on one side between points.

    Without them it falls back to the original bounce-gap grouping.  That is a real
    production path, not just a test shim -- automatic calibration can fail, and degrading to
    the old behaviour beats segmenting on a coordinate that may be inverted.
    """
    if not math.isfinite(maximum_gap_seconds) or maximum_gap_seconds < 0:
        raise ValueError("maximum_gap_seconds must be finite and non-negative")
    if calibration is None or net_geometry is None:
        return _group_by_bounce_gap(bounce_frames, points, maximum_gap_seconds)
    if params.uses_pose and pose is None:
        raise ValueError("these rally parameters need player pose")
    rallies = _group_by_features(
        bounce_frames, points, calibration, net_geometry, params, duration_seconds, pose)
    # An explicit clip rejection is a valid empty result, not a reason to bring
    # background-table detections back through the legacy bounce grouper.
    if not rallies and bounce_frames and params.clip_filter is None:
        # The segmenter found nothing where the bounce detector did see something. That means
        # its inputs are wrong -- a mis-resolved net axis, a bad calibration, a trajectory too
        # short to fill a feature window -- not that the video has no rallies. Returning an
        # empty analysis would be a total failure, so degrade to the older, looser grouping.
        return _group_by_bounce_gap(bounce_frames, points, maximum_gap_seconds)
    return rallies


def _group_by_features(
    bounce_frames: Sequence[int],
    points: Sequence[TrajectoryPoint],
    calibration: TableCalibration,
    net_geometry: NetGeometry,
    params: RallyParams,
    duration_seconds: float | None,
    pose: PoseSignals | None = None,
) -> tuple[RallySummary, ...]:
    if not points:
        return ()
    features = rally_features(points, bounce_frames, calibration, net_geometry,
                              pose if params.uses_pose else None)
    intervals = segment(features, params, duration_seconds)
    if not intervals:
        return ()

    times = features.time
    frames = np.array([point.frame for point in points], dtype=np.int64)
    bounce_times = np.sort(np.array(
        [point.time for point in points if point.frame in set(bounce_frames)],
        dtype=np.float64))
    probability = 1.0 / (1.0 + np.exp(-np.clip(logits(features, params), -30, 30)))
    table_bounce_times, table_bounce_sides = _table_bounces(
        points, bounce_frames, calibration, net_geometry)

    summaries = []
    for start_time, end_time in intervals:
        start_index = int(np.clip(np.searchsorted(times, start_time), 0, len(times) - 1))
        end_index = int(np.clip(np.searchsorted(times, end_time) - 1, 0, len(times) - 1))
        counted = int(np.searchsorted(bounce_times, end_time, side="left")
                      - np.searchsorted(bounce_times, start_time, side="left"))
        summaries.append(RallySummary(
            start_frame=int(frames[start_index]),
            end_frame=int(frames[max(end_index, start_index)]),
            start_time=float(start_time),
            end_time=float(end_time),
            # The result schema requires a positive count and the highlight filter reads it,
            # so a rally the bounce detector missed still reports 1 rather than 0.
            bounce_count=max(1, counted),
            **_rally_evidence(start_time, end_time, params, times, probability,
                              table_bounce_times, table_bounce_sides),
        ))
    return tuple(summaries)


def _table_bounces(points, bounce_frames, calibration, net_geometry):
    """(times, sides) of bounces that landed on the table; side 1 is the positive net offset."""
    by_frame = {point.frame: point for point in points}
    found = [by_frame[frame] for frame in bounce_frames if frame in by_frame]
    if not found:
        return np.zeros(0), np.zeros(0, dtype=int)
    table_x, table_y = calibration.image_to_table_array(
        [point.x for point in found], [point.y for point in found])
    on_table = (
        (np.abs(table_x - TABLE_LENGTH_CM / 2) <= TABLE_LENGTH_CM / 2 + TABLE_LENGTH_MARGIN_CM)
        & (np.abs(table_y - TABLE_WIDTH_CM / 2) <= TABLE_WIDTH_CM / 2 + TABLE_WIDTH_MARGIN_CM))
    offset = np.where(net_geometry.axis == "length", table_x, table_y) - net_geometry.position_cm
    times = np.array([point.time for point in found])
    order = np.argsort(times[on_table])
    return times[on_table][order], (offset[on_table] > 0).astype(int)[order]


def _rally_evidence(start, end, params, times, probability, bounce_times, bounce_sides):
    """What the review step and the score decoder read about one clip."""
    play = (times >= start + params.lead_in_seconds) & (times < end - params.lead_out_seconds)
    if not play.any():
        play = (times >= start) & (times < end)
    confidence = float(probability[play].mean()) if play.any() else None
    inside = (bounce_times >= start) & (bounce_times < end)
    in_play = inside & (bounce_times < end - params.lead_out_seconds)
    return {
        "confidence": round(confidence, 4) if confidence is not None else None,
        # the serve lands on the server's own side first
        "serve_side": int(bounce_sides[inside][0]) if inside.any() else None,
        # the last good bounce is on the side of whoever failed to return it
        "last_bounce_side": (int(bounce_sides[in_play][-1]) if in_play.any()
                             else int(bounce_sides[inside][-1]) if inside.any() else None),
    }


def _group_by_bounce_gap(
    bounce_frames: Sequence[int],
    points: Sequence[TrajectoryPoint],
    maximum_gap_seconds: float,
) -> tuple[RallySummary, ...]:
    by_frame = {point.frame: point for point in points}
    bounces = sorted(
        {frame: by_frame[frame] for frame in bounce_frames if frame in by_frame}.values(),
        key=lambda point: (point.time, point.frame),
    )
    groups: list[list[TrajectoryPoint]] = []
    current: list[TrajectoryPoint] = []
    for bounce in bounces:
        if current and bounce.time - current[-1].time > maximum_gap_seconds:
            if len(current) >= 2:
                groups.append(current)
            current = []
        current.append(bounce)
    if len(current) >= 2:
        groups.append(current)
    return tuple(
        RallySummary(
            start_frame=group[0].frame,
            end_frame=group[-1].frame,
            start_time=group[0].time,
            end_time=group[-1].time,
            bounce_count=len(group),
        )
        for group in groups
    )
