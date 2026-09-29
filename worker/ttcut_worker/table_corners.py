"""Recover the table when the keypoint model cannot agree on four corners.

From a camera near one end or corner of the table the model sees two or three corners
reliably and guesses the rest -- the far ones are behind the net, or a player is in front.
What stays visible is the table's white edge stripe (every regulation table has one, whatever
the colour of its top) and the net, which the model finds consistently.

So candidate outlines are built from the corners the model does agree on:
  * follow the white edge from each such corner and close the outline where edges meet;
  * the same outline read as only the near half of the table, ending at the net;
  * two agreed corners plus the two points where the net meets the table's sides.
The net must sit across the middle of the table, so the candidate that puts the model's net
points closest to mid-table wins -- and if none is close, calibration still fails and the
operator places the corners by hand.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM

# Keypoint indices in table_analyze.KEYPOINT_LABELS order.
CORNER_INDICES = (0, 1, 4, 5)
NET_SIDE_INDICES = (2, 3)                 # center_left, center_right: net meets a table side
NET_POINT_INDICES = (2, 3, 6, 7, 8)       # every keypoint that lies on the net line

CLUSTER_RADIUS_FRACTION = 0.012
MIN_CLUSTER_SUPPORT = 2
# A calibration is accepted only if the model's net points land this close to mid-table.
MAX_NET_ERROR_CM = 25.0
# A corner the model finds in this many samples is real: the result must keep it as a corner.
STRONG_CORNER_SUPPORT = 5
STRONG_CORNER_TOLERANCE_FRACTION = CLUSTER_RADIUS_FRACTION
RIDGE_KERNEL = 11
RIDGE_MIN = 22
RAY_STEP_DEGREES = 0.5
MIN_RAY_SCORE = 0.3
MIN_SIDE_COVERAGE = 0.3
# An outline whose every side runs along white stripe this much is confirmed by the table's
# own edges; the stripe stops at the real corners, so the largest confirmed outline wins.
CONFIRMED_SIDE_COVERAGE = 0.5

_TABLE = np.float32([[0, 0], [TABLE_LENGTH_CM, 0], [TABLE_LENGTH_CM, TABLE_WIDTH_CM], [0, TABLE_WIDTH_CM]])
_HALF = TABLE_LENGTH_CM / 2


@dataclass(frozen=True)
class RecoveredTable:
    points: dict[str, list[float]]   # top_left..bottom_left; the top edge is a long side
    method: str                      # "edge_outline", "edge_outline_half" or "net_sides_half"
    net_error_cm: float


def _clusters(points: Sequence[np.ndarray], radius: float) -> list[tuple[np.ndarray, int]]:
    groups: list[list[np.ndarray]] = []
    for point in points:
        for group in groups:
            if np.linalg.norm(np.mean(group, axis=0) - point) <= radius:
                group.append(point)
                break
        else:
            groups.append([point])
    return [(np.median(group, axis=0), len(group)) for group in groups if len(group) >= MIN_CLUSTER_SUPPORT]


def _keypoint_clusters(predictions, indices, width: int) -> list[tuple[np.ndarray, int]]:
    points = [np.asarray(prediction["points"][index], dtype=np.float64)
              for prediction in predictions for index in indices if prediction["valid"][index]]
    return _clusters(points, CLUSTER_RADIUS_FRACTION * width)


def _white_ridges(image_bgr: np.ndarray) -> np.ndarray:
    """Thin lines whiter -- brighter and less saturated -- than either side of them."""
    import cv2

    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV).astype(np.float32)
    whiteness = np.clip(hsv[..., 2] * (1.0 - hsv[..., 1] / 255.0), 0, 255).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (RIDGE_KERNEL, RIDGE_KERNEL))
    return (cv2.morphologyEx(whiteness, cv2.MORPH_TOPHAT, kernel) > RIDGE_MIN).astype(np.uint8)


def _coverage(mask: np.ndarray, p: np.ndarray, q: np.ndarray, band: int = 2) -> float:
    count = max(2, int(np.hypot(*(q - p))))
    t = np.linspace(0.04, 0.96, count)[:, None]
    points = np.rint(p + t * (q - p)).astype(int)
    height, width = mask.shape
    inside = ((points[:, 0] >= band) & (points[:, 0] < width - band)
              & (points[:, 1] >= band) & (points[:, 1] < height - band))
    if inside.sum() < 0.9 * count:
        return 0.0
    points = points[inside]
    hit = np.zeros(len(points), dtype=bool)
    for dx in range(-band, band + 1):
        for dy in range(-band, band + 1):
            hit |= mask[points[:, 1] + dy, points[:, 0] + dx] > 0
    return float(hit.mean())


def _edge_directions(mask: np.ndarray, origin: np.ndarray, length: float,
                     count: int = 4, min_separation: float = 8.0) -> list[np.ndarray]:
    """Directions from a corner that stay on white edge pixels, strongest first."""
    height, width = mask.shape
    radii = np.arange(4, max(6, int(length)))
    angles = np.arange(0.0, 360.0, RAY_STEP_DEGREES)
    scores = np.zeros(len(angles))
    for i, degrees in enumerate(angles):
        direction = np.array([math.cos(math.radians(degrees)), math.sin(math.radians(degrees))])
        points = np.rint(origin[None] + radii[:, None] * direction[None]).astype(int)
        inside = ((points[:, 0] >= 1) & (points[:, 0] < width - 1)
                  & (points[:, 1] >= 1) & (points[:, 1] < height - 1))
        if inside.sum() < 0.7 * len(radii):
            continue
        p = points[inside]
        hit = (mask[p[:, 1], p[:, 0]] | mask[p[:, 1] + 1, p[:, 0]] | mask[p[:, 1] - 1, p[:, 0]]
               | mask[p[:, 1], p[:, 0] + 1] | mask[p[:, 1], p[:, 0] - 1]) > 0
        run = len(hit) if hit.all() else int(np.argmin(hit))
        scores[i] = hit.mean() * inside.mean() + 0.5 * run / len(radii)
    picks: list[float] = []
    for i in np.argsort(-scores):
        if scores[i] < MIN_RAY_SCORE or len(picks) == count:
            break
        if all(min(abs(angles[i] - a), 360 - abs(angles[i] - a)) >= min_separation for a in picks):
            picks.append(float(angles[i]))
    return [_refine_direction(mask, origin, a, 3.0 * length) for a in picks]


def _refine_direction(mask: np.ndarray, origin: np.ndarray, degrees: float, length: float) -> np.ndarray:
    """Tune a coarse edge direction so the white run from the corner goes as far as it can.

    Half a degree is nothing over a short ray but walks off a 2 px stripe over a long edge,
    which puts the far corner short of the real one.
    """
    height, width = mask.shape
    radii = np.arange(4, max(6, int(length)))
    best = (-1.0, degrees)
    for candidate in np.arange(degrees - 1.5, degrees + 1.5 + 1e-9, 0.1):
        direction = np.array([math.cos(math.radians(candidate)), math.sin(math.radians(candidate))])
        points = np.rint(origin[None] + radii[:, None] * direction[None]).astype(int)
        inside = ((points[:, 0] >= 1) & (points[:, 0] < width - 1)
                  & (points[:, 1] >= 1) & (points[:, 1] < height - 1))
        p = points[inside]
        hit = (mask[p[:, 1], p[:, 0]] | mask[p[:, 1] + 1, p[:, 0]] | mask[p[:, 1] - 1, p[:, 0]]) > 0
        # length of the run, forgiving gaps of a few pixels (net posts, compression)
        gaps = np.flatnonzero(~hit)
        run = len(hit)
        for start in gaps:
            if not hit[start:start + 6].any():
                run = int(start)
                break
        score = run + 0.5 * hit[:max(run, 1)].mean()
        if score > best[0]:
            best = (score, candidate)
    return np.array([math.cos(math.radians(best[1])), math.sin(math.radians(best[1]))])


def _aligned(direction: np.ndarray, p: np.ndarray, q: np.ndarray, tolerance: float = 5.0) -> bool:
    towards = (q - p) / (np.linalg.norm(q - p) + 1e-12)
    return math.degrees(math.acos(float(np.clip(np.dot(direction, towards), -1, 1)))) < tolerance


def _meet(p, d, q, e):
    matrix = np.column_stack([d, -e])
    if abs(np.linalg.det(matrix)) < 1e-6:
        return None
    s, t = np.linalg.solve(matrix, q - p)
    return p + s * d if s > 0 and t > 0 else None


def _outlines(mask, anchors, directions):
    """Quads with every anchor as a corner and every side along a white edge."""
    if len(anchors) == 3:
        for middle in range(3):
            a, c = (i for i in range(3) if i != middle)
            for da in directions[a]:
                if _aligned(da, anchors[a], anchors[middle]) or _aligned(da, anchors[a], anchors[c]):
                    continue
                for dc in directions[c]:
                    if _aligned(dc, anchors[c], anchors[middle]) or _aligned(dc, anchors[c], anchors[a]):
                        continue
                    hidden = _meet(anchors[a], da, anchors[c], dc)
                    if hidden is not None:
                        yield [anchors[a], hidden, anchors[c], anchors[middle]]
    elif len(anchors) == 2:
        a, b = anchors
        span = float(np.linalg.norm(b - a))
        for da in (d for d in directions[0] if not _aligned(d, a, b)):
            for db in (d for d in directions[1] if not _aligned(d, b, a)):
                for sa in np.linspace(0.08, 1.2, 36) * span:
                    corner_a = a + sa * da
                    cov, corner_b = max(((_coverage(mask, corner_a, b + sb * db), b + sb * db)
                                         for sb in np.linspace(0.08, 1.2, 36) * span),
                                        key=lambda item: item[0])
                    if cov > 0.45:
                        yield [a, corner_a, corner_b, b]


def _plausible(quad: np.ndarray, width: int, height: int) -> bool:
    import cv2

    if not np.isfinite(quad).all():
        return False
    if ((quad[:, 0] < -0.1 * width).any() or (quad[:, 0] > 1.1 * width).any()
            or (quad[:, 1] < -0.1 * height).any() or (quad[:, 1] > 1.1 * height).any()):
        return False
    area = cv2.contourArea(quad.astype(np.float32))
    return bool(cv2.isContourConvex(quad.astype(np.float32)) and 0.004 * width * height < area < 0.5 * width * height)


def _readings(quad: np.ndarray):
    """Every way of reading a four-point outline as table corners, whole or near half."""
    import cv2

    for shift in range(4):
        ring = np.roll(quad.astype(np.float32), -shift, axis=0)
        for order in (ring, ring[[0, 3, 2, 1]]):
            yield "full", order
            half = cv2.getPerspectiveTransform(
                order, np.float32([[0, 0], [_HALF, 0], [_HALF, TABLE_WIDTH_CM], [0, TABLE_WIDTH_CM]]))
            yield "half", cv2.perspectiveTransform(_TABLE[None], np.linalg.inv(half))[0]


def _net_error(corners: np.ndarray, net_points) -> float | None:
    import cv2

    to_table = cv2.getPerspectiveTransform(corners.astype(np.float32), _TABLE)
    mapped = cv2.perspectiveTransform(np.float32([[p for p, _ in net_points]]), to_table)[0]
    # the model also fires on other tables' nets and on floor marks: only points on or near
    # this table count
    near = [abs(x - _HALF) for x, y in mapped
            if np.isfinite(x) and -40 <= x <= TABLE_LENGTH_CM + 40 and -40 <= y <= TABLE_WIDTH_CM + 40]
    return float(np.median(near)) if len(near) >= 2 else None


def recover_table(frames: Sequence[np.ndarray], predictions, width: int, height: int,
                  validate=None) -> RecoveredTable | None:
    """`validate(calibration)` raises for a table the caller would reject."""
    from .calibration import TableCalibration
    from .errors import CalibrationError

    corner_clusters = _keypoint_clusters(predictions, CORNER_INDICES, width)
    anchors = [point for point, _ in corner_clusters]
    strong = [point for point, support in corner_clusters if support >= STRONG_CORNER_SUPPORT]
    net_points = _keypoint_clusters(predictions, NET_POINT_INDICES, width)
    if len(anchors) < 2 or len(net_points) < 2:
        return None
    image = np.median(np.stack(list(frames)), axis=0).astype(np.uint8)
    mask = _white_ridges(image)
    span = max(float(np.ptp(np.array(anchors), axis=0).max()), 0.12 * width)
    directions = [_edge_directions(mask, anchor, 0.3 * span) for anchor in anchors]

    # (source, outline, how many agreed corners it is built on exactly)
    outlines: list[tuple[str, np.ndarray, int]] = []
    for size in (3, 2):
        for subset in itertools.combinations(range(len(anchors)), size):
            for quad in _outlines(mask, [anchors[i] for i in subset], [directions[i] for i in subset]):
                quad = np.array(quad)
                sides = [_coverage(mask, quad[k], quad[(k + 1) % 4]) for k in range(4)]
                if min(sides) >= MIN_SIDE_COVERAGE:
                    outlines.append(("edge_outline", quad, size))
    # two agreed corners and the net's ends on the table sides make the near half
    net_sides = [point for point, _ in _keypoint_clusters(predictions, NET_SIDE_INDICES, width)]
    for (a, b), (c, d) in itertools.product(itertools.combinations(anchors, 2),
                                            itertools.permutations(net_sides, 2)):
        outlines.append(("net_sides", np.array([a, c, d, b]), 2))

    ranked: list[tuple[float, str, np.ndarray]] = []
    for source, quad, used in outlines:
        if not _plausible(quad, width, height):
            continue
        for kind, corners in _readings(quad):
            if source == "net_sides" and kind == "full":
                continue
            if not _plausible(corners, width, height):
                continue
            error = _net_error(corners, net_points)
            if error is not None and error <= MAX_NET_ERROR_CM:
                method = "net_sides_half" if source == "net_sides" else (
                    "edge_outline" if kind == "full" else "edge_outline_half")
                sides = [(_coverage(mask, corners[k], corners[(k + 1) % 4]),
                          float(np.linalg.norm(corners[(k + 1) % 4] - corners[k]))) for k in range(4)]
                confirmed = method == "edge_outline" and min(c for c, _ in sides) >= CONFIRMED_SIDE_COVERAGE
                # stripe the outline explains, less outline with no stripe under it: stopping
                # short of a corner loses the first, running past it adds the second
                evidence = sum(c * n for c, n in sides) - 0.5 * sum((1 - c) * n for c, n in sides)
                ranked.append((error, method, corners, confirmed, evidence, used))

    def keeps_strong_corners(corners: np.ndarray) -> bool:
        tolerance = STRONG_CORNER_TOLERANCE_FRACTION * width
        return all(np.min(np.hypot(*(corners - point).T)) <= tolerance for point in strong)

    # Best net fit first, among readings that keep every strongly agreed corner (unless none
    # does -- a strong corner can belong to a neighbouring table); the first reading the
    # calibration itself accepts wins.
    import cv2

    keeping = [item for item in ranked if keeps_strong_corners(item[2])] or ranked
    # An outline the white edges confirm on all four sides beats any reading of the net, and
    # among those the one the stripe fits best is the table. Otherwise the best net fit.
    # Outlines built exactly on more agreed corners come first: the model's corners are more
    # precise than any line intersection.
    confirmed = sorted((item for item in keeping if item[3]), key=lambda item: (-item[5], -item[4]))
    unconfirmed = sorted((item for item in keeping if not item[3]), key=lambda item: item[0])
    for error, method, corners, *_ in confirmed + unconfirmed:
        # corners are in table order (0,0) (L,0) (L,W) (0,W): the top edge is a long side
        for order in (corners, corners[[3, 2, 1, 0]]):
            points = dict(zip(("top_left", "top_right", "bottom_right", "bottom_left"),
                              [[round(float(v), 2) for v in point] for point in order]))
            try:
                calibration = TableCalibration.from_points(width, height, points)
                if validate is not None:
                    validate(calibration)
            except (CalibrationError, ValueError):
                continue
            except Exception as error_:
                if type(error_).__name__ != "AutoCalibrationError":
                    raise
                continue
            return RecoveredTable(points, method, round(error, 2))
    return None
