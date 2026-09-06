from __future__ import annotations

import numpy as np
import pytest

from ttcut_worker.calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM, TableCalibration
from ttcut_worker.rally_features import (
    CROSSING_MAX_GAP_SECONDS,
    FEATURE_NAMES,
    NET_DEADBAND_CM,
    _crossings,
    rally_features,
)
from ttcut_worker.table_geometry import resolve_net_geometry
from ttcut_worker.types import TrajectoryPoint

WIDTH, HEIGHT = 1920, 1080
POINTS = {
    "top_left": [717.0, 539.0], "top_right": [1264.0, 573.0],
    "bottom_right": [976.0, 679.0], "bottom_left": [537.0, 633.0],
}
FPS = 30.0


def setup():
    calibration = TableCalibration.from_points(WIDTH, HEIGHT, POINTS)
    return calibration, resolve_net_geometry(calibration)


def track(table_positions, visible=None, start_frame: int = 0):
    """A trajectory laid out by table-space position, one sample per analysed frame."""
    calibration, _ = setup()
    points = []
    for index, position in enumerate(table_positions):
        seen = True if visible is None else visible[index]
        if seen and position is not None:
            x, y = calibration.table_to_image(*position)
            points.append(TrajectoryPoint(
                frame=start_frame + index, time=(start_frame + index) / FPS,
                visibility=1, x=int(round(x)), y=int(round(y)),
                source="blurball", confidence=1.0))
        else:
            points.append(TrajectoryPoint(
                frame=start_frame + index, time=(start_frame + index) / FPS,
                visibility=0, x=0, y=0, source="missing", confidence=0.0))
    return points


def _crossing_count(points) -> int:
    """The raw number of net crossings, before any windowing."""
    calibration, geometry = setup()
    table_x, table_y = calibration.image_to_table_array(
        np.array([p.x for p in points], dtype=float), np.array([p.y for p in points], dtype=float))
    visible = np.array([bool(p.visibility) for p in points])
    side = np.where(visible,
                    (table_x if geometry.axis == "length" else table_y) - geometry.position_cm,
                    0.0)
    usable = visible & (np.abs(side) > NET_DEADBAND_CM)
    frame = np.array([p.frame for p in points], dtype=np.int64)
    return int(_crossings(side, usable, frame, CROSSING_MAX_GAP_SECONDS * FPS).sum())


def features(points, bounces=()):
    calibration, geometry = setup()
    return rally_features(points, bounces, calibration, geometry)


def alternating(samples: int, period: int = 10):
    """Ball bouncing back and forth across the net."""
    half = TABLE_WIDTH_CM / 2
    return [((40.0 if (index // period) % 2 == 0 else TABLE_LENGTH_CM - 40.0), half)
            for index in range(samples)]


def one_sided(samples: int):
    half = TABLE_WIDTH_CM / 2
    return [(40.0, half) for _ in range(samples)]


def test_alternating_play_scores_high_side_balance_and_crossings():
    result = features(track(alternating(120)))
    middle = slice(30, 90)
    assert result.column("side_balance")[middle].mean() > 0.85
    assert result.column("cross_rate")[middle].mean() > 1.0


def test_one_sided_ball_scores_no_crossings_and_low_side_balance():
    result = features(track(one_sided(120)))
    assert result.column("cross_rate").max() == 0.0
    assert result.column("side_balance").max() < 1e-9


def test_a_dip_into_the_deadband_and_back_is_not_a_crossing():
    half = TABLE_WIDTH_CM / 2
    near = TABLE_LENGTH_CM / 2 - 40.0
    inside = TABLE_LENGTH_CM / 2 - NET_DEADBAND_CM / 2  # within the deadband
    positions = ([(near, half)] * 20 + [(inside, half)] * 4 + [(near, half)] * 20)
    points = track(positions)
    assert _crossing_count(points) == 0
    assert features(points).column("cross_rate").max() == 0.0


def test_a_pass_through_the_deadband_counts_exactly_one_crossing():
    half = TABLE_WIDTH_CM / 2
    centre = TABLE_LENGTH_CM / 2
    positions = (
        [(centre - 40.0, half)] * 20
        + [(centre - NET_DEADBAND_CM / 2, half), (centre, half), (centre + NET_DEADBAND_CM / 2, half)]
        + [(centre + 40.0, half)] * 20
    )
    points = track(positions)
    assert _crossing_count(points) == 1
    assert (features(points).column("cross_rate") > 0).any()


def test_visibility_gaps_break_speed_but_not_the_feature_matrix():
    positions = alternating(60)
    seen = [True] * 60
    for index in range(20, 24):     # a 4-frame dropout
        seen[index] = False
    result = features(track(positions, visible=seen))
    assert np.isfinite(result.matrix).all()
    assert result.column("visible_frac").min() < 1.0


def test_every_feature_is_finite_for_a_wholly_invisible_trajectory():
    result = features(track([None] * 90, visible=[False] * 90))
    assert result.matrix.shape == (90, len(FEATURE_NAMES))
    assert np.isfinite(result.matrix).all()
    assert result.column("visible_frac").max() == 0.0
    assert result.column("side_balance").max() == 0.0


def test_windows_shrink_at_the_array_edges():
    # visible_frac over an all-visible track must be exactly 1 everywhere, including the
    # first and last samples, which is only true if the window shrinks rather than pads.
    result = features(track(alternating(60)))
    assert result.column("visible_frac") == pytest.approx(np.ones(60))


def test_bounce_rate_tracks_the_supplied_bounce_frames():
    points = track(alternating(120))
    bounces = list(range(0, 120, 10))
    result = features(points, bounces)
    assert result.column("bounce_rate").max() > 0.0
    assert features(points, ()).column("bounce_rate").max() == 0.0


def test_empty_trajectory_returns_an_empty_matrix():
    result = features([])
    assert result.matrix.shape[0] == 0
