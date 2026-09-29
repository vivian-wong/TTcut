"""Per-frame signals that separate a rally in progress from the dead time between points.

The bounce-gap grouper this replaces cannot tell the two apart: between points a player
bounces the ball on one side of the table, so bounces keep firing and the gap never opens.
What actually distinguishes play is that the ball *alternates across the net*, which needs
table-space coordinates rather than bounce timing.

Every feature is a centred sliding window over the analysed frames (~30 fps), computed with
cumulative sums so the fitter can evaluate thousands of parameter settings cheaply. Windows
shrink at the ends of the array rather than wrapping or padding.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .blurball_bounce import TABLE_LENGTH_MARGIN_CM, TABLE_WIDTH_MARGIN_CM
from .calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM, TableCalibration
from .pose import POSE_FEATURE_NAMES, PoseSignals, pose_feature_matrix
from .table_geometry import NetGeometry
from .types import TrajectoryPoint

# A ball within this distance of the net line is not yet on either side: it stops jitter and
# a hovering net-cord ball from registering as a crossing. Roughly the net width plus tracker
# jitter; a fixed constant, deliberately not fitted.
NET_DEADBAND_CM = 12.0
# A crossing has to be observed. If the ball was lost for longer than this, we do not know
# that it crossed, so we do not claim it did.
CROSSING_MAX_GAP_SECONDS = 0.4
# Speed is undefined across a longer dropout. Mirrors blurball_bounce's interpolation limit.
MAX_SPEED_GAP_FRAMES = 2

WINDOW_SECONDS = {
    "side_balance": 1.5,
    "cross_rate": 1.5,
    "visible_frac": 1.0,
    "log_speed": 0.5,
    "bounce_rate": 2.0,
    "over_table_frac": 1.5,
}
FEATURE_NAMES = ("side_balance", "cross_rate", "visible_frac",
                 "log_speed", "bounce_rate", "over_table_frac")
# Ball features followed by player-pose features, for when pose is available.
POSE_AUGMENTED_FEATURE_NAMES = FEATURE_NAMES + POSE_FEATURE_NAMES
MAX_CROSS_RATE = 6.0
MAX_BOUNCE_RATE = 4.0
# A window needs at least this many detections before its ball-position features mean anything.
MIN_VISIBLE_SAMPLES = 3


@dataclass(frozen=True)
class RallyFeatures:
    time: np.ndarray
    matrix: np.ndarray          # (frames, len(names)), column order = names
    analysis_fps: float
    names: tuple[str, ...] = FEATURE_NAMES

    def column(self, name: str) -> np.ndarray:
        return self.matrix[:, self.names.index(name)]

    def columns(self, names: Sequence[str]) -> np.ndarray:
        missing = [name for name in names if name not in self.names]
        if missing:
            raise ValueError(f"rally features lack {', '.join(missing)}")
        return self.matrix[:, [self.names.index(name) for name in names]]


def _window_sums(values: np.ndarray, half: int) -> tuple[np.ndarray, np.ndarray]:
    """Centred window sums and the number of samples each window actually spans."""
    count = len(values)
    cumulative = np.concatenate([[0.0], np.cumsum(values, dtype=np.float64)])
    index = np.arange(count)
    low = np.maximum(index - half, 0)
    high = np.minimum(index + half + 1, count)
    return cumulative[high] - cumulative[low], (high - low).astype(np.float64)


def _ratio(numerator: np.ndarray, denominator: np.ndarray, minimum: float = 1.0) -> np.ndarray:
    """Safe division that yields 0 where there is not enough evidence."""
    return np.where(denominator >= minimum, numerator / np.maximum(denominator, 1e-9), 0.0)


def _crossings(side: np.ndarray, usable: np.ndarray, frame: np.ndarray,
               max_gap_frames: float) -> np.ndarray:
    """Mark frames where the ball arrived on the opposite side of the net.

    Looks back to the last sample that was clear of the deadband rather than to the previous
    sample, so a ball passing through the deadband over two or three frames registers exactly
    one crossing instead of none.
    """
    crossings = np.zeros(len(side), dtype=np.float64)
    previous_index = -1
    previous_sign = 0
    for index in np.flatnonzero(usable):
        sign = 1 if side[index] > 0 else -1
        if (previous_index >= 0 and sign != previous_sign
                and frame[index] - frame[previous_index] <= max_gap_frames):
            crossings[index] = 1.0
        previous_index, previous_sign = int(index), sign
    return crossings


def rally_features(points: Sequence[TrajectoryPoint], bounce_frames: Sequence[int],
                   calibration: TableCalibration, net_geometry: NetGeometry,
                   pose: PoseSignals | None = None) -> RallyFeatures:
    count = len(points)
    time = np.array([point.time for point in points], dtype=np.float64)
    frame = np.array([point.frame for point in points], dtype=np.int64)
    visible = np.array([point.visibility for point in points], dtype=bool)
    names = POSE_AUGMENTED_FEATURE_NAMES if pose is not None else FEATURE_NAMES
    if count == 0:
        return RallyFeatures(time, np.zeros((0, len(names))), 30.0, names)

    intervals = np.diff(time)
    positive = intervals[intervals > 0]
    sample_seconds = float(np.median(positive)) if positive.size else 1.0 / 30.0
    analysis_fps = 1.0 / sample_seconds

    table_x, table_y = calibration.image_to_table_array(
        np.array([point.x for point in points], dtype=np.float64),
        np.array([point.y for point in points], dtype=np.float64),
    )
    side = np.where(net_geometry.axis == "length", table_x, table_y) - net_geometry.position_cm
    side = np.where(visible, side, 0.0)

    # --- ball position relative to the net
    clear_of_net = visible & (np.abs(side) > NET_DEADBAND_CM)
    on_far_side = clear_of_net & (side > 0)
    crossings = _crossings(side, clear_of_net, frame,
                           CROSSING_MAX_GAP_SECONDS * analysis_fps)

    # --- ball over the table at all
    over_table = visible & (
        (np.abs(table_x - TABLE_LENGTH_CM / 2) <= TABLE_LENGTH_CM / 2 + TABLE_LENGTH_MARGIN_CM)
        & (np.abs(table_y - TABLE_WIDTH_CM / 2) <= TABLE_WIDTH_CM / 2 + TABLE_WIDTH_MARGIN_CM)
    )

    # --- table-space speed, only where two detections are close enough to connect
    speed = np.zeros(count, dtype=np.float64)
    speed_valid = np.zeros(count, dtype=bool)
    if count > 1:
        step_frames = np.diff(frame)
        step_seconds = np.diff(time)
        connected = (visible[1:] & visible[:-1]
                     & (step_frames <= MAX_SPEED_GAP_FRAMES) & (step_seconds > 0))
        distance = np.hypot(np.diff(table_x), np.diff(table_y))
        with np.errstate(divide="ignore", invalid="ignore"):
            values = np.where(connected, distance / np.where(step_seconds > 0, step_seconds, 1.0), 0.0)
        speed[1:] = values
        speed_valid[1:] = connected

    # log1p compresses the tail, so a window mean is robust without needing a sliding median.
    log_speed = np.where(speed_valid, np.log1p(speed), 0.0)

    bounce = np.zeros(count, dtype=np.float64)
    position_of_frame = {int(value): index for index, value in enumerate(frame)}
    for bounce_frame in bounce_frames:
        index = position_of_frame.get(int(bounce_frame))
        if index is not None:
            bounce[index] = 1.0

    def half_window(name: str) -> int:
        return max(1, int(round(WINDOW_SECONDS[name] * analysis_fps / 2)))

    visible_float = visible.astype(np.float64)

    seen, span = _window_sums(visible_float, half_window("side_balance"))
    far = _window_sums(on_far_side.astype(np.float64), half_window("side_balance"))[0]
    near = _window_sums((clear_of_net & ~on_far_side).astype(np.float64),
                        half_window("side_balance"))[0]
    sided = far + near
    fraction = _ratio(far, sided, MIN_VISIBLE_SAMPLES)
    side_balance = np.where(sided >= MIN_VISIBLE_SAMPLES, 1.0 - 2.0 * np.abs(fraction - 0.5), 0.0)

    crossed, cross_span = _window_sums(crossings, half_window("cross_rate"))
    cross_rate = np.minimum(crossed / np.maximum(cross_span * sample_seconds, 1e-9), MAX_CROSS_RATE)

    seen_short, span_short = _window_sums(visible_float, half_window("visible_frac"))
    visible_frac = _ratio(seen_short, span_short)

    speed_sum, _ = _window_sums(log_speed, half_window("log_speed"))
    speed_count, _ = _window_sums(speed_valid.astype(np.float64), half_window("log_speed"))
    log_speed_feature = _ratio(speed_sum, speed_count, MIN_VISIBLE_SAMPLES)

    bounced, bounce_span = _window_sums(bounce, half_window("bounce_rate"))
    bounce_rate = np.minimum(
        bounced / np.maximum(bounce_span * sample_seconds, 1e-9), MAX_BOUNCE_RATE)

    over, _ = _window_sums(over_table.astype(np.float64), half_window("over_table_frac"))
    seen_over, _ = _window_sums(visible_float, half_window("over_table_frac"))
    over_table_frac = _ratio(over, seen_over, MIN_VISIBLE_SAMPLES)

    matrix = np.stack([
        side_balance, cross_rate, visible_frac,
        log_speed_feature, bounce_rate, over_table_frac,
    ], axis=1)
    if pose is not None:
        matrix = np.hstack([matrix, pose_feature_matrix(pose, time)])
    if not np.isfinite(matrix).all():
        raise ValueError("rally features produced a non-finite value")
    return RallyFeatures(time=time, matrix=matrix, analysis_fps=analysis_fps, names=names)
