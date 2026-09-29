from __future__ import annotations

import cv2
import numpy as np

from ttcut_worker.calibration import TableCalibration
from ttcut_worker.table_corners import recover_table
from ttcut_worker.table_geometry import resolve_net_geometry

WIDTH, HEIGHT = 1280, 720
# A corner-on view: A left, D hidden far corner, C right, B front (nearest the camera).
A, D, C, B = (273.0, 342.0), (530.0, 315.0), (700.0, 339.0), (523.0, 377.0)
TRUE = TableCalibration.from_points(WIDTH, HEIGHT, {
    "top_left": list(A), "top_right": list(D), "bottom_right": list(C), "bottom_left": list(B)})


def frame(top_bgr=(150, 70, 30)) -> np.ndarray:
    image = np.full((HEIGHT, WIDTH, 3), (160, 110, 60), np.uint8)       # blue-ish wall
    image[400:] = (170, 160, 150)                                        # light floor
    quad = np.int32([A, D, C, B])
    cv2.fillPoly(image, [quad], top_bgr)
    cv2.polylines(image, [quad], True, (245, 245, 245), 2, cv2.LINE_AA)  # white edge stripe
    # the net across the middle hides the far corner region
    left, right = TRUE.table_to_image(137, -15.25), TRUE.table_to_image(137, 167.75)
    net = np.int32([left, right, (right[0], right[1] - 16), (left[0], left[1] - 20)])
    cv2.fillPoly(image, [net], (40, 40, 40))
    return image


def predictions(samples: int = 9) -> list[dict]:
    """The model agrees on A, B and C, guesses the hidden corner, and finds the net."""
    out = []
    net_side_a = TRUE.table_to_image(137, 0)
    net_side_b = TRUE.table_to_image(137, 152.5)
    net_centre = TRUE.table_to_image(137, 76.25)
    rng = np.random.default_rng(0)
    for _ in range(samples):
        points = np.zeros((13, 2))
        valid = np.zeros(13, bool)
        guess = rng.uniform([300, 200], [900, 600])            # a different wrong guess each time
        for index, point in ((0, A), (1, B), (4, C), (5, guess), (2, net_side_a), (3, net_side_b),
                             (8, net_centre)):
            points[index] = point
            valid[index] = True
        out.append({"points": points, "valid": valid})
    return out


def corner_error(points: dict) -> float:
    recovered = np.array([points[name] for name in ("top_left", "top_right", "bottom_right", "bottom_left")])
    truth = np.array(TRUE.points)
    # the recovered ring may start anywhere and run either way
    best = min(np.abs(np.roll(ring, shift, axis=0) - truth).max()
               for ring in (recovered, recovered[::-1]) for shift in range(4))
    return float(best)


# The two back edges meet at a shallow angle in a corner-on view (~13 degrees here), so a
# fraction of a degree on either moves the hidden corner several pixels. On the real matches
# this accuracy still gave 0 missed rallies.
HIDDEN_CORNER_TOLERANCE = 15


def test_the_hidden_corner_is_recovered_from_the_edges_and_the_net():
    recovered = recover_table([frame()] * 5, predictions(), WIDTH, HEIGHT)
    assert recovered is not None
    assert corner_error(recovered.points) < HIDDEN_CORNER_TOLERANCE
    assert recovered.net_error_cm < 10


def test_a_green_table_is_found_the_same_way():
    recovered = recover_table([frame(top_bgr=(60, 120, 40))] * 5, predictions(), WIDTH, HEIGHT)
    assert recovered is not None and corner_error(recovered.points) < HIDDEN_CORNER_TOLERANCE


def test_the_recovered_table_puts_the_net_across_its_length():
    recovered = recover_table([frame()] * 5, predictions(), WIDTH, HEIGHT)
    calibration = TableCalibration.from_points(WIDTH, HEIGHT, recovered.points)
    geometry = resolve_net_geometry(calibration, {"table_recovery": {
        "method": recovered.method, "net_error_cm": recovered.net_error_cm, "net_axis": "length"}})
    assert geometry.axis == "length" and geometry.source == "keypoints"
    x, _ = calibration.image_to_table(*TRUE.table_to_image(137, 76.25))
    assert abs(x - 137) < 10


def test_nothing_is_returned_when_the_model_agrees_on_only_one_corner():
    lonely = predictions()
    rng = np.random.default_rng(1)
    for prediction in lonely:
        for index in (1, 4):                    # B and C become different guesses each sample
            prediction["points"][index] = rng.uniform([100, 100], [1200, 650])
    assert recover_table([frame()] * 5, lonely, WIDTH, HEIGHT) is None
