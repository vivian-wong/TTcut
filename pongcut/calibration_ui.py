from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Sequence

from ttcut_worker.calibration import TableCalibration
from ttcut_worker.errors import CalibrationError


def _cv2():
    import cv2

    return cv2


def _has_display() -> bool:
    if sys.platform.startswith("linux"):
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return True


def _read_frame(path: Path, seconds: float):
    cv2 = _cv2()
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise CalibrationError("The video cannot be opened for calibration.")
    capture.set(cv2.CAP_PROP_POS_MSEC, max(0.0, seconds) * 1000.0)
    ok, frame = capture.read()
    if not ok or frame is None:
        capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = capture.read()
    capture.release()
    if not ok or frame is None:
        raise CalibrationError("A calibration frame could not be decoded.")
    return frame


def _display_frame(frame, maximum_width: int = 1280, maximum_height: int = 820):
    height, width = frame.shape[:2]
    scale = min(1.0, maximum_width / width, maximum_height / height)
    if scale == 1.0:
        return frame.copy(), scale
    cv2 = _cv2()
    return cv2.resize(frame, (round(width * scale), round(height * scale))), scale


def _draw(frame, points: Sequence[Sequence[float]], scale: float, message: str):
    cv2 = _cv2()
    canvas = frame.copy()
    display_points = [
        (round(float(point[0]) * scale), round(float(point[1]) * scale))
        for point in points
    ]
    if len(display_points) >= 2:
        for first, second in zip(display_points, display_points[1:]):
            cv2.line(canvas, first, second, (0, 220, 0), 2, cv2.LINE_AA)
    if len(display_points) == 4:
        cv2.line(canvas, display_points[-1], display_points[0], (0, 220, 0), 2, cv2.LINE_AA)
    for index, point in enumerate(display_points, start=1):
        cv2.circle(canvas, point, 8, (0, 0, 255), -1, cv2.LINE_AA)
        cv2.putText(
            canvas,
            str(index),
            (point[0] + 10, point[1] - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
    cv2.rectangle(canvas, (0, 0), (canvas.shape[1], 42), (0, 0, 0), -1)
    cv2.putText(
        canvas,
        message,
        (12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.62,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )
    return canvas


def confirm_or_correct(
    video_path: str | Path,
    calibration: TableCalibration | None,
    preview_seconds: float,
) -> TableCalibration:
    if not _has_display():
        if calibration is not None:
            print("No display detected; accepting automatic calibration.")
            return calibration
        raise CalibrationError("Manual calibration requires a graphical session.")

    cv2 = _cv2()
    path = Path(video_path)
    frame = _read_frame(path, preview_seconds)
    height, width = frame.shape[:2]
    display_frame, scale = _display_frame(frame)
    points = list(calibration.points) if calibration is not None else []
    manual = calibration is None
    message = (
        "Enter accept | R recalibrate | Esc cancel"
        if not manual
        else "Click TL, TR, BR, BL | U undo | C clear | Enter accept"
    )

    try:
        cv2.namedWindow("PongCut calibration", cv2.WINDOW_NORMAL)
    except cv2.error as exc:
        if calibration is not None:
            print(f"Calibration window unavailable; accepting automatic calibration ({exc}).")
            return calibration
        raise CalibrationError("The calibration window could not be opened.") from exc

    def on_mouse(event, x, y, _flags, _param):
        if event == cv2.EVENT_LBUTTONDOWN and manual and len(points) < 4:
            points.append((x / scale, y / scale))

    cv2.setMouseCallback("PongCut calibration", on_mouse)
    try:
        while True:
            shown = _draw(display_frame, points, scale, message)
            cv2.imshow("PongCut calibration", shown)
            key = cv2.waitKey(30) & 0xFF
            if key in (13, 10):
                if not manual and calibration is not None:
                    return calibration
                if len(points) != 4:
                    message = "Four points are required before pressing Enter."
                    continue
                try:
                    return TableCalibration.from_points(width, height, points)
                except CalibrationError as exc:
                    message = f"Invalid points: {exc}"
                    continue
            if key == 27:
                raise CalibrationError("Calibration cancelled.")
            if key in (ord("r"), ord("R")):
                manual = True
                points.clear()
                message = "Click TL, TR, BR, BL | U undo | C clear | Enter accept"
            elif key in (ord("u"), ord("U"), 8):
                if manual and points:
                    points.pop()
            elif key in (ord("c"), ord("C")) and manual:
                points.clear()
    finally:
        cv2.destroyWindow("PongCut calibration")
