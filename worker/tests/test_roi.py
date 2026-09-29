from __future__ import annotations

import math

import pytest

from ttcut_worker.calibration import TableCalibration
from ttcut_worker.errors import AnalysisRoiError
from ttcut_worker.roi import (
    DEFAULT_HEIGHT_RATIO,
    DEFAULT_LENGTH_MARGIN_RATIO,
    DEFAULT_ROI_MODEL_SCALE,
    DEFAULT_WIDTH_MARGIN_RATIO,
    AnalysisRoiConfig,
    AnalysisRoi,
    build_analysis_roi,
    model_dimensions,
)


def calibration() -> TableCalibration:
    return TableCalibration.from_points(
        2000,
        1000,
        [[500, 300], [1500, 300], [1500, 700], [500, 700]],
    )


def test_default_roi_config_uses_requested_table_proportions():
    assert DEFAULT_HEIGHT_RATIO == 0.5
    assert DEFAULT_LENGTH_MARGIN_RATIO == pytest.approx(35.0 / 274.0)
    assert DEFAULT_WIDTH_MARGIN_RATIO == pytest.approx(25.0 / 152.5)
    assert DEFAULT_ROI_MODEL_SCALE == pytest.approx(1.25)


def test_default_roi_model_dimensions_use_the_adopted_125_percent_scale():
    roi = AnalysisRoi(
        x0=0,
        y0=0,
        x1=840,
        y1=480,
        projected_polygon=((0.0, 0.0),) * 4,
        top_padding_pixels=0.0,
        source_width=1920,
        source_height=1080,
    )

    assert model_dimensions(roi, 1920, 1080) == (280, 160)


def test_analysis_roi_is_the_outer_bbox_and_extends_above_the_table():
    roi = build_analysis_roi(
        calibration(),
        AnalysisRoiConfig(
            height_ratio=0.1,
            length_margin_ratio=0.0,
            width_margin_ratio=0.0,
        ),
    )

    # The table itself is [500, 300]..[1500, 700]. The two long projected
    # edges are 1000 px, so the 0.1 height ratio moves the top to y=200.
    assert roi.bbox == (500, 200, 1500, 700)
    assert roi.width == 1000
    assert roi.height == 500
    assert roi.top_padding_pixels == pytest.approx(100.0)
    assert len(roi.projected_polygon) == 4


def test_analysis_roi_clips_an_expanded_projection_to_source_frame():
    roi = build_analysis_roi(
        calibration(),
        AnalysisRoiConfig(
            height_ratio=0.0,
            length_margin_ratio=0.5,
            width_margin_ratio=0.5,
        ),
    )

    assert roi.bbox == (0, 100, 2000, 900)
    assert roi.width == 2000
    assert roi.height == 800


def test_analysis_roi_uses_longer_projected_edge_under_perspective():
    perspective = TableCalibration.from_points(
        1000,
        600,
        [[400, 200], [650, 220], [750, 500], [250, 450]],
    )

    roi = build_analysis_roi(
        perspective,
        AnalysisRoiConfig(
            height_ratio=0.2,
            length_margin_ratio=0.0,
            width_margin_ratio=0.0,
        ),
    )

    # The bottom projected length edge is longer than the top edge, so the
    # upper bound is floor(200 - hypot(500, 50) * 0.2) = 99.
    assert roi.bbox == (250, 99, 750, 500)


def test_analysis_roi_rejects_invalid_parameters_with_structured_error():
    with pytest.raises(AnalysisRoiError) as error:
        build_analysis_roi(
            calibration(),
            AnalysisRoiConfig(
                height_ratio=-0.1,
                length_margin_ratio=0.0,
                width_margin_ratio=0.0,
            ),
        )

    assert error.value.code == "ANALYSIS_ROI_FAILED"
    assert error.value.recoverable is False


def test_model_dimensions_rejects_degenerate_roi_with_structured_error():
    roi = AnalysisRoi(
        x0=10,
        y0=10,
        x1=10,
        y1=20,
        projected_polygon=((10.0, 10.0),) * 4,
        top_padding_pixels=0.0,
        source_width=100,
        source_height=80,
    )

    with pytest.raises(AnalysisRoiError) as error:
        model_dimensions(roi, 100, 80)

    assert error.value.code == "ANALYSIS_ROI_FAILED"
    assert error.value.recoverable is False


def test_analysis_roi_rejects_non_finite_projection():
    with pytest.raises(AnalysisRoiError):
        build_analysis_roi(
            calibration(),
            AnalysisRoiConfig(
                height_ratio=math.inf,
                length_margin_ratio=0.0,
                width_margin_ratio=0.0,
            ),
        )


def _roi(width, height, points):
    return build_analysis_roi(TableCalibration.from_points(width, height, points), AnalysisRoiConfig())


IMG_4833_TABLE = {"top_left": [717.0, 539.0], "top_right": [1264.0, 573.0],
                  "bottom_right": [976.0, 679.0], "bottom_left": [537.0, 633.0]}
MATCH2_TABLE = {"top_left": [272.5, 342.5], "top_right": [563.0, 323.0],
                "bottom_right": [702.5, 340.0], "bottom_left": [522.5, 377.5]}


def test_the_roi_scale_puts_the_ball_at_a_fixed_model_size():
    from ttcut_worker.roi import (
        MODEL_REFERENCE_WIDTH, TARGET_BALL_MODEL_PIXELS, ball_source_pixels, roi_model_scale,
    )
    for width, height, table in ((1920, 1080, IMG_4833_TABLE), (1280, 720, MATCH2_TABLE)):
        roi = _roi(width, height, table)
        ball = ball_source_pixels(roi) * MODEL_REFERENCE_WIDTH / width * roi_model_scale(roi)
        assert ball == pytest.approx(TARGET_BALL_MODEL_PIXELS)


def test_the_rule_keeps_img_4833_at_the_scale_it_was_fitted_at():
    from ttcut_worker.roi import roi_model_scale
    # the segmenter's parameters were fitted at the old fixed 1.25 on this video
    assert roi_model_scale(_roi(1920, 1080, IMG_4833_TABLE)) == pytest.approx(1.25, abs=0.02)


def test_a_small_720p_table_is_enlarged_and_the_scale_is_bounded():
    from ttcut_worker.roi import MAX_ROI_MODEL_SCALE, MIN_ROI_MODEL_SCALE, roi_model_scale
    assert roi_model_scale(_roi(1280, 720, MATCH2_TABLE)) > 1.6
    tiny = _roi(1920, 1080, {"top_left": [900, 500], "top_right": [1050, 502],
                             "bottom_right": [1045, 560], "bottom_left": [895, 558]})
    huge = _roi(1920, 1080, {"top_left": [100, 300], "top_right": [1800, 320],
                             "bottom_right": [1700, 1000], "bottom_left": [200, 980]})
    assert roi_model_scale(tiny) == MAX_ROI_MODEL_SCALE
    assert roi_model_scale(huge) == MIN_ROI_MODEL_SCALE
