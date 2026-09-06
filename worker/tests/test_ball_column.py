from __future__ import annotations

import math

import pytest

from ttcut_worker.blurball_predictor import BLURBALL_MAX_DISPLACEMENT_PIXELS, _OnlineTracker
from ttcut_worker.calibration import TableCalibration
from ttcut_worker.errors import AnalysisRoiError
from ttcut_worker.roi import AnalysisRoiConfig, BallColumn, ball_column, build_analysis_roi

# The table read off IMG_4833.MOV: a diamond seen from one corner, so the
# footprint's lower edge is a different y at every x.
POINTS = {
    "top_left": [717.0, 539.0], "top_right": [1264.0, 573.0],
    "bottom_right": [976.0, 679.0], "bottom_left": [537.0, 633.0],
}


def column() -> BallColumn:
    calibration = TableCalibration.from_points(1920, 1080, POINTS)
    return ball_column(build_analysis_roi(calibration, AnalysisRoiConfig()))


def test_column_accepts_the_table_surface_and_everything_above_it():
    region = column()
    bottom = region.lower_bound(900.0)
    assert bottom is not None
    assert region.contains(900.0, bottom)  # on the expanded footprint
    assert region.contains(900.0, 300.0)  # a lobbed ball
    assert region.contains(900.0, 0.0)  # the top of the frame


def test_column_rejects_below_the_footprint_and_either_side_of_it():
    region = column()
    assert not region.contains(900.0, 900.0)  # floor in front of the table
    assert not region.contains(300.0, 400.0)  # left of the table's span
    assert not region.contains(1600.0, 400.0)  # right of the table's span
    assert not region.contains(900.0, -1.0)
    assert not region.contains(float("nan"), 300.0)


def test_column_lower_bound_follows_the_projected_footprint():
    region = column()
    near = region.lower_bound(900.0)
    far = region.lower_bound(1400.0)
    assert near is not None and far is not None
    # The near corner of a diamond sits lower in the image than the far one.
    assert near > far
    assert region.lower_bound(region.x0 - 1.0) is None


def test_column_ceiling_can_exclude_whatever_sits_above_the_reachable_height():
    calibration = TableCalibration.from_points(1920, 1080, POINTS)
    roi = build_analysis_roi(calibration, AnalysisRoiConfig())
    region = ball_column(roi, ceiling_y=float(roi.y0))
    assert region.contains(900.0, float(roi.y0))
    assert not region.contains(900.0, float(roi.y0) - 1.0)
    with pytest.raises(AnalysisRoiError):
        ball_column(roi, ceiling_y=-1.0)


def test_tracker_discards_detections_outside_the_ball_column():
    tracker = _OnlineTracker(BLURBALL_MAX_DISPLACEMENT_PIXELS, column())
    # A strong detection on a background table, left of this table's span.
    assert tracker.update(((300.0, 400.0, 9.0),)) is None
    # A weaker one over the table is still preferred over nothing.
    assert tracker.update(((900.0, 400.0, 1.0),)) == (900.0, 400.0, 1.0)
    # The gate applies before the displacement gate, so an out-of-column
    # detection can never become the tracked position.
    assert tracker.update(((905.0, 405.0, 0.5), (300.0, 400.0, 9.0))) == (905.0, 405.0, 0.5)


def test_tracker_without_a_region_keeps_its_previous_behaviour():
    tracker = _OnlineTracker(BLURBALL_MAX_DISPLACEMENT_PIXELS)
    assert tracker.update(((300.0, 400.0, 9.0),)) == (300.0, 400.0, 9.0)


def test_tracker_keeps_the_column_gate_after_it_has_locked_on():
    # Regression: the displacement gate used to re-filter the raw detections, which
    # silently threw away the column gate on every frame after the first lock-on.
    region = column()
    tracker = _OnlineTracker(BLURBALL_MAX_DISPLACEMENT_PIXELS, region)
    bottom = region.lower_bound(900.0)
    assert bottom is not None
    inside = (900.0, bottom - 10.0, 1.0)
    assert tracker.update((inside,)) == inside
    # On the floor in front of the table, but only 50 px away, so the displacement
    # gate cannot reject it and the column gate is the only thing standing in its way.
    outside = (900.0, bottom + 40.0, 9.0)
    assert not region.contains(outside[0], outside[1])
    assert math.hypot(outside[0] - inside[0], outside[1] - inside[1]) < BLURBALL_MAX_DISPLACEMENT_PIXELS
    assert tracker.update((outside,)) is None
