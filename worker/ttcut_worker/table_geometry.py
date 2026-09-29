"""Which table axis the net bisects, and where along it the net sits.

Everything the rally segmenter does rests on a signed "which side of the net" coordinate, so
this has to be resolved before any feature can be computed.

``TableCalibration.homography`` maps ``top_left -> (0, 0)`` and ``top_right -> (274, 0)``, so
in the ordinary side-on case table x is the length axis and the net is at x = 137.  That is not
guaranteed: ``table_analyze._order_corners`` assigns top/bottom purely by the image y-order of
the four corner keypoints, without consulting the model's own close/far semantics, so a camera
placed behind an end of the table yields a transposed homography whose net lies at y = 76.25.

Getting this backwards would silently invert every feature, so it is resolved once, explicitly,
and recorded in the result's provenance.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal, Sequence

from .calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM, TableCalibration

NetAxis = Literal["length", "width"]
NetSource = Literal["keypoints", "aspect"]

# The keypoints that sit on the net line, from table_analyze.KEYPOINT_LABELS.
NET_LINE_LABELS = ("center_left", "center_right")
# How far apart (cm) the two net keypoints may drift along an axis for that axis to
# count as "constant" along the net line.
MAX_NET_AXIS_DRIFT_CM = 20.0


@dataclass(frozen=True)
class NetGeometry:
    axis: NetAxis
    position_cm: float
    half_span_cm: float
    source: NetSource

    def offset(self, table_x: float, table_y: float) -> float:
        """Signed distance from the net, in cm. Sign picks the side."""
        return (table_x if self.axis == "length" else table_y) - self.position_cm


LENGTH_NET = NetGeometry("length", TABLE_LENGTH_CM / 2, TABLE_LENGTH_CM / 2, "aspect")
WIDTH_NET = NetGeometry("width", TABLE_WIDTH_CM / 2, TABLE_WIDTH_CM / 2, "aspect")


def _from_keypoints(calibration: TableCalibration, table_analysis: dict) -> NetGeometry | None:
    """Exact: map the two net-line keypoints into table space and see which axis they share."""
    samples = table_analysis.get("samples") if isinstance(table_analysis, dict) else None
    if not isinstance(samples, Sequence):
        return None
    for sample in samples:
        found: dict[str, tuple[float, float]] = {}
        for keypoint in (sample or {}).get("keypoints", ()):
            if keypoint.get("label") in NET_LINE_LABELS and keypoint.get("valid"):
                found[keypoint["label"]] = (float(keypoint["x"]), float(keypoint["y"]))
        if len(found) != len(NET_LINE_LABELS):
            continue
        left = calibration.image_to_table(*found["center_left"])
        right = calibration.image_to_table(*found["center_right"])
        drift_x, drift_y = abs(left[0] - right[0]), abs(left[1] - right[1])
        if drift_x <= MAX_NET_AXIS_DRIFT_CM < drift_y:
            return NetGeometry("length", (left[0] + right[0]) / 2,
                               TABLE_LENGTH_CM / 2, "keypoints")
        if drift_y <= MAX_NET_AXIS_DRIFT_CM < drift_x:
            return NetGeometry("width", (left[1] + right[1]) / 2,
                               TABLE_WIDTH_CM / 2, "keypoints")
    return None


def _from_aspect(calibration: TableCalibration) -> NetGeometry | None:
    """Fallback for hand-placed calibrations: which edge pair looks like the long one?

    The top/bottom edges map to the 274 cm length and the left/right edges to the 152.5 cm
    width, so their projected pixel lengths should sit near that ratio.  Foreshortening moves
    the measurement a long way, but the two hypotheses predict ratios that differ by more than
    3x, so the choice stays unambiguous.
    """
    top_left, top_right, bottom_right, bottom_left = calibration.points

    def edge(a: tuple[float, float], b: tuple[float, float]) -> float:
        return math.hypot(a[0] - b[0], a[1] - b[1])

    across = (edge(top_left, top_right) + edge(bottom_left, bottom_right)) / 2
    down = (edge(top_left, bottom_left) + edge(top_right, bottom_right)) / 2
    if across <= 0 or down <= 0:
        return None
    measured = math.log(across / down)
    upright = math.log(TABLE_LENGTH_CM / TABLE_WIDTH_CM)
    transposed = math.log(TABLE_WIDTH_CM / TABLE_LENGTH_CM)
    if abs(measured - upright) <= abs(measured - transposed):
        return LENGTH_NET
    return WIDTH_NET


def resolve_net_geometry(calibration: TableCalibration | None,
                         table_analysis: dict | None = None) -> NetGeometry | None:
    """Best available net line, or ``None`` when the geometry cannot be trusted.

    ``None`` is a supported answer: the caller falls back to the legacy bounce-gap grouper
    rather than segmenting on an inverted coordinate.
    """
    if calibration is None:
        return None
    recovery = table_analysis.get("table_recovery") if isinstance(table_analysis, dict) else None
    if isinstance(recovery, dict) and recovery.get("net_axis") == "length":
        # a recovered table was checked against the net line and ordered long side first
        return NetGeometry("length", TABLE_LENGTH_CM / 2, TABLE_LENGTH_CM / 2, "keypoints")
    if table_analysis:
        resolved = _from_keypoints(calibration, table_analysis)
        if resolved is not None:
            return resolved
    return _from_aspect(calibration)
