from __future__ import annotations

import numpy as np
import pytest

from ttcut_worker.calibration import TableCalibration
from ttcut_worker.errors import AutoCalibrationError
from ttcut_worker.table_analyze import (
    CORNER_INDICES,
    KEYPOINT_LABELS,
    _select_coherent_corner_pair,
    _validate_table_geometry,
)

WIDTH = 1920
HEIGHT = 1080
# A real table read off IMG_4833.MOV: a diamond seen from one corner.
GOOD = {
    "top_left": [717.0, 539.0], "top_right": [1264.0, 573.0],
    "bottom_right": [976.0, 679.0], "bottom_left": [537.0, 633.0],
}


def prediction(label: str, corners: dict[str, list[float]], drift: float = 0.0) -> dict:
    points = np.zeros((len(KEYPOINT_LABELS), 2), dtype=np.float64)
    valid = np.zeros(len(KEYPOINT_LABELS), dtype=bool)
    ordered = [corners["bottom_left"], corners["bottom_right"], corners["top_left"], corners["top_right"]]
    for index, corner in zip(CORNER_INDICES, ordered):
        points[index] = np.asarray(corner, dtype=np.float64) + drift
        valid[index] = True
    return {"label": label, "points": points, "valid": valid,
            "activations": np.ones(len(KEYPOINT_LABELS))}


def test_geometry_accepts_a_table_read_off_real_footage():
    _validate_table_geometry(TableCalibration.from_points(WIDTH, HEIGHT, GOOD))


def test_geometry_rejects_opposite_edges_that_cannot_be_one_table():
    stretched = dict(GOOD, top_left=[120.0, 539.0], top_right=[1800.0, 573.0])
    calibration = TableCalibration.from_points(WIDTH, HEIGHT, stretched)
    with pytest.raises(AutoCalibrationError, match="implausible table length edges"):
        _validate_table_geometry(calibration)


def test_coherent_pair_accepts_two_samples_that_agree():
    predictions = [prediction("first", GOOD), prediction("last", GOOD, drift=4.0)]
    assert _select_coherent_corner_pair(predictions, WIDTH, HEIGHT) == (0, 1)


def test_coherent_pair_refuses_two_samples_that_disagree():
    # Only two samples pass validation, so without a ceiling the least-bad pair
    # is accepted no matter how far apart the two tables actually are.
    predictions = [prediction("first", GOOD), prediction("last", GOOD, drift=90.0)]
    with pytest.raises(AutoCalibrationError, match="disagreed about the table corners"):
        _select_coherent_corner_pair(predictions, WIDTH, HEIGHT)


# --- net geometry -----------------------------------------------------------------

from ttcut_worker.calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM  # noqa: E402
from ttcut_worker.table_geometry import resolve_net_geometry  # noqa: E402


def net_sample(calibration: TableCalibration, left_table, right_table) -> dict:
    """A table_analysis payload whose net keypoints sit at the given table coordinates."""
    left = calibration.table_to_image(*left_table)
    right = calibration.table_to_image(*right_table)
    return {"samples": [{"keypoints": [
        {"label": "center_left", "x": left[0], "y": left[1], "valid": True},
        {"label": "center_right", "x": right[0], "y": right[1], "valid": True},
    ]}]}


def test_net_falls_on_the_length_axis_for_a_side_on_table():
    geometry = resolve_net_geometry(TableCalibration.from_points(WIDTH, HEIGHT, GOOD))
    assert geometry is not None
    assert geometry.axis == "length"
    assert geometry.position_cm == pytest.approx(TABLE_LENGTH_CM / 2)
    assert geometry.source == "aspect"


def test_net_falls_on_the_width_axis_when_the_homography_is_transposed():
    # An end-on camera: _order_corners picks the short edge as "top", so the calibrated
    # quad is the table rotated a quarter turn and the net runs along table y.
    transposed = {
        "top_left": [880.0, 300.0], "top_right": [1040.0, 305.0],
        "bottom_right": [1180.0, 900.0], "bottom_left": [740.0, 890.0],
    }
    geometry = resolve_net_geometry(TableCalibration.from_points(WIDTH, HEIGHT, transposed))
    assert geometry is not None
    assert geometry.axis == "width"
    assert geometry.position_cm == pytest.approx(TABLE_WIDTH_CM / 2)


def test_net_keypoints_win_over_the_aspect_guess():
    calibration = TableCalibration.from_points(WIDTH, HEIGHT, GOOD)
    # Keypoints that run along table y at a x that is NOT the midpoint: only the
    # keypoint resolver can see this, and it must override the aspect default.
    analysis = net_sample(calibration, (150.0, 5.0), (150.0, TABLE_WIDTH_CM - 5.0))
    geometry = resolve_net_geometry(calibration, analysis)
    assert geometry is not None
    assert geometry.source == "keypoints"
    assert geometry.axis == "length"
    assert geometry.position_cm == pytest.approx(150.0, abs=1.0)


def test_net_geometry_offset_signs_the_two_halves():
    geometry = resolve_net_geometry(TableCalibration.from_points(WIDTH, HEIGHT, GOOD))
    assert geometry.offset(10.0, 76.0) < 0
    assert geometry.offset(TABLE_LENGTH_CM - 10.0, 76.0) > 0


def test_net_geometry_is_none_without_a_calibration():
    assert resolve_net_geometry(None) is None
