from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM, TableCalibration
from .errors import AnalysisRoiError


DEFAULT_HEIGHT_RATIO = 0.5
DEFAULT_LENGTH_MARGIN_CM = 35.0
DEFAULT_WIDTH_MARGIN_CM = 25.0
DEFAULT_LENGTH_MARGIN_RATIO = DEFAULT_LENGTH_MARGIN_CM / TABLE_LENGTH_CM
DEFAULT_WIDTH_MARGIN_RATIO = DEFAULT_WIDTH_MARGIN_CM / TABLE_WIDTH_CM
MODEL_STRIDE = 8
MODEL_REFERENCE_WIDTH = 512
MODEL_REFERENCE_HEIGHT = 288
DEFAULT_ROI_MODEL_SCALE = 1.25
# BlurBall loses the ball once it is much under ~1.6 model pixels, and gets worse again when
# it is blown up far beyond that, so the ROI is scaled to put the ball at a fixed size rather
# than by resolution. The ball's size is read off the table: the ROI polygon is the table
# footprint plus its margins, a known area, so a 4 cm ball's side in pixels follows from the
# polygon's pixel area. Measured 2026-09-28: IMG_4833 (1080p) has a ~4.7 px ball, 1.6 model
# px at the old fixed 1.25; two 720p matches have ~2 px balls, 1.0 model px at 1.25, where
# BlurBall found the ball in 23% of in-play frames against 43% once enlarged.
TARGET_BALL_MODEL_PIXELS = 1.6
BALL_DIAMETER_CM = 4.0
MIN_ROI_MODEL_SCALE = 1.0
MAX_ROI_MODEL_SCALE = 3.0
# Dev-only override (scripts/rally_cache.py --roi-model-scale); None applies the rule.
ROI_MODEL_SCALE_OVERRIDE: float | None = None


def _polygon_area(polygon) -> float:
    points = list(polygon)
    return 0.5 * abs(sum(x0 * y1 - x1 * y0
                         for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])))


def ball_source_pixels(roi: "AnalysisRoi") -> float:
    """Side of the ball's footprint in source pixels, averaged over the table."""
    length = TABLE_LENGTH_CM * (1 + 2 * DEFAULT_LENGTH_MARGIN_RATIO)
    width = TABLE_WIDTH_CM * (1 + 2 * DEFAULT_WIDTH_MARGIN_RATIO)
    return math.sqrt(_polygon_area(roi.projected_polygon) * BALL_DIAMETER_CM ** 2
                     / (length * width))


def roi_model_scale(roi: "AnalysisRoi") -> float:
    """BlurBall input pixels per reference pixel that put the ball at TARGET_BALL_MODEL_PIXELS."""
    if ROI_MODEL_SCALE_OVERRIDE is not None:
        return ROI_MODEL_SCALE_OVERRIDE
    per_reference = MODEL_REFERENCE_WIDTH / roi.source_width
    ball = ball_source_pixels(roi) * per_reference
    if not ball > 0:
        return DEFAULT_ROI_MODEL_SCALE
    return min(MAX_ROI_MODEL_SCALE, max(MIN_ROI_MODEL_SCALE, TARGET_BALL_MODEL_PIXELS / ball))


@dataclass(frozen=True)
class AnalysisRoiConfig:
    height_ratio: float = DEFAULT_HEIGHT_RATIO
    length_margin_ratio: float = DEFAULT_LENGTH_MARGIN_RATIO
    width_margin_ratio: float = DEFAULT_WIDTH_MARGIN_RATIO

    def validate(self) -> None:
        values = (self.height_ratio, self.length_margin_ratio, self.width_margin_ratio)
        if not all(math.isfinite(float(value)) and float(value) >= 0 for value in values):
            raise AnalysisRoiError("Analysis ROI parameters must be finite and non-negative.")


@dataclass(frozen=True)
class BallColumn:
    """Where a ball can be: over the table, or anywhere straight up from it.

    The expanded table footprint swept vertically to the top of the frame. A
    detection outside this column is something else in the venue — most often a
    ball in play on a background table, which the online tracker will otherwise
    follow through the dead time between rallies.
    """

    polygon: tuple[tuple[float, float], ...]
    # The top of the column. 0.0 is the top of the frame; raising it to an
    # ROI's `y0` would also exclude whatever sits above the ball's reachable
    # height, such as a background table in the same image column.
    ceiling_y: float = 0.0

    @property
    def x0(self) -> float:
        return min(x for x, _ in self.polygon)

    @property
    def x1(self) -> float:
        return max(x for x, _ in self.polygon)

    def lower_bound(self, x: float) -> float | None:
        """The largest polygon y at this x, i.e. the bottom of the column."""
        if not math.isfinite(x):
            return None
        bound: float | None = None
        for (first_x, first_y), (second_x, second_y) in zip(
            self.polygon, (*self.polygon[1:], self.polygon[0]),
        ):
            low, high = sorted((first_x, second_x))
            if not low <= x <= high:
                continue
            if math.isclose(first_x, second_x, abs_tol=1e-9):
                candidate = max(first_y, second_y)
            else:
                ratio = (x - first_x) / (second_x - first_x)
                candidate = first_y + ratio * (second_y - first_y)
            if math.isfinite(candidate) and (bound is None or candidate > bound):
                bound = candidate
        return bound

    def contains(self, x: float, y: float) -> bool:
        if not math.isfinite(x) or not math.isfinite(y) or y < self.ceiling_y:
            return False
        if not self.x0 <= x <= self.x1:
            return False
        bound = self.lower_bound(x)
        return bound is not None and y <= bound


def ball_column(roi: "AnalysisRoi", ceiling_y: float = 0.0) -> BallColumn:
    """Sweep an analysis ROI's projected table footprint up to `ceiling_y`."""
    if not math.isfinite(ceiling_y) or ceiling_y < 0:
        raise AnalysisRoiError("The ball column ceiling must be finite and non-negative.")
    polygon = tuple(
        (float(x), float(y)) for x, y in roi.projected_polygon
        if math.isfinite(x) and math.isfinite(y)
    )
    if len(polygon) < 3:
        raise AnalysisRoiError("The projected table footprint has no ball column.")
    return BallColumn(polygon, float(ceiling_y))


@dataclass(frozen=True)
class AnalysisRoi:
    x0: int
    y0: int
    x1: int
    y1: int
    projected_polygon: tuple[tuple[float, float], ...]
    top_padding_pixels: float
    source_width: int
    source_height: int

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return self.x0, self.y0, self.x1, self.y1

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0


def model_dimensions(
    roi: AnalysisRoi | None,
    source_width: int,
    source_height: int,
) -> tuple[int, int]:
    if source_width <= 0 or source_height <= 0:
        raise AnalysisRoiError("Source video dimensions are invalid for ROI analysis.")
    if roi is None:
        return MODEL_REFERENCE_WIDTH, MODEL_REFERENCE_HEIGHT
    if roi.source_width != source_width or roi.source_height != source_height:
        raise AnalysisRoiError(
            "The analysis ROI dimensions do not match the decoded source video.",
        )
    if roi.width <= 0 or roi.height <= 0:
        raise AnalysisRoiError("The analysis ROI has no pixels.")

    scale = roi_model_scale(roi)

    def scaled_stride_size(raw_size: float) -> int:
        base_size = math.ceil(raw_size / MODEL_STRIDE) * MODEL_STRIDE
        scaled_size = base_size * scale
        nearest_integer = round(scaled_size)
        if math.isclose(scaled_size, nearest_integer, abs_tol=1e-9):
            scaled_size = nearest_integer
        return max(
            MODEL_STRIDE,
            math.ceil(scaled_size / MODEL_STRIDE) * MODEL_STRIDE,
        )

    width = max(
        MODEL_STRIDE,
        scaled_stride_size(roi.width * MODEL_REFERENCE_WIDTH / source_width),
    )
    height = max(
        MODEL_STRIDE,
        scaled_stride_size(roi.height * MODEL_REFERENCE_HEIGHT / source_height),
    )
    return int(width), int(height)


def _project_table_points(calibration: TableCalibration, points: np.ndarray) -> np.ndarray:
    projected = np.asarray([calibration.table_to_image(float(x), float(y)) for x, y in points], dtype=np.float64)
    if projected.shape != (4, 2) or not np.isfinite(projected).all():
        raise AnalysisRoiError("The table-space ROI could not be projected into the video frame.")
    return projected


def build_analysis_roi(
    calibration: TableCalibration,
    config: AnalysisRoiConfig | None = None,
) -> AnalysisRoi:
    config = config or AnalysisRoiConfig()
    config.validate()
    calibration.validate()

    length_margin = TABLE_LENGTH_CM * config.length_margin_ratio
    width_margin = TABLE_WIDTH_CM * config.width_margin_ratio
    expanded = np.asarray([
        [-length_margin, -width_margin],
        [TABLE_LENGTH_CM + length_margin, -width_margin],
        [TABLE_LENGTH_CM + length_margin, TABLE_WIDTH_CM + width_margin],
        [-length_margin, TABLE_WIDTH_CM + width_margin],
    ], dtype=np.float64)
    projected = _project_table_points(calibration, expanded)

    original_long_edges = _project_table_points(calibration, np.asarray([
        [0.0, 0.0],
        [TABLE_LENGTH_CM, 0.0],
        [TABLE_LENGTH_CM, TABLE_WIDTH_CM],
        [0.0, TABLE_WIDTH_CM],
    ], dtype=np.float64))
    long_edge_lengths = (
        float(np.linalg.norm(original_long_edges[1] - original_long_edges[0])),
        float(np.linalg.norm(original_long_edges[2] - original_long_edges[3])),
    )
    long_edge_pixels = max(long_edge_lengths)
    if not math.isfinite(long_edge_pixels) or long_edge_pixels <= 0:
        raise AnalysisRoiError("The projected table long edge is invalid.")
    top_padding = config.height_ratio * long_edge_pixels

    raw_x0 = math.floor(float(np.min(projected[:, 0])))
    raw_x1 = math.ceil(float(np.max(projected[:, 0])))
    raw_y0 = math.floor(float(np.min(projected[:, 1])) - top_padding)
    raw_y1 = math.ceil(float(np.max(projected[:, 1])))
    x0 = max(0, min(calibration.video_width, raw_x0))
    x1 = max(0, min(calibration.video_width, raw_x1))
    y0 = max(0, min(calibration.video_height, raw_y0))
    y1 = max(0, min(calibration.video_height, raw_y1))
    if x1 <= x0 or y1 <= y0:
        raise AnalysisRoiError("The projected analysis ROI is empty or degenerate.")
    return AnalysisRoi(
        x0,
        y0,
        x1,
        y1,
        tuple((float(x), float(y)) for x, y in projected),
        float(top_padding),
        calibration.video_width,
        calibration.video_height,
    )
