from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator

from .errors import VideoError
from .timestamp import TimestampResolver, valid_fps
from .types import TimeSource

MINIMUM_DECODE_COMPLETION_RATIO = 0.9
ANALYSIS_TARGET_FPS = 30.0
MINIMUM_ANALYSIS_FPS = 20.0


def analysis_frame_stride(
    fps: float | int | None,
    target_fps: float = ANALYSIS_TARGET_FPS,
    minimum_fps: float = MINIMUM_ANALYSIS_FPS,
) -> int:
    """Sample high-frame-rate sources near the frame rate the detector expects.

    Every displacement gate in `blurball_bounce` is expressed in pixels per
    analysed frame and was tuned on roughly 30 fps footage. A 60 fps source
    halves the per-frame motion, so those gates reject real table contacts
    unless the analysed frame rate is brought back into the tuned range.
    """
    if not valid_fps(fps):
        return 1
    value = float(fps)
    stride = max(1, int(round(value / target_fps)))
    while stride > 1 and value / stride < minimum_fps:
        stride -= 1
    return stride


@dataclass(frozen=True)
class VideoInfo:
    path: Path
    width: int
    height: int
    fps: float | None
    metadata_frame_count: int | None
    decoded_frame_count: int | None
    duration: float | None
    time_source_summary: str = "not_decoded"
    # Frames pulled from the decoder, which exceeds `decoded_frame_count`
    # whenever the analysis samples the source at a lower frame rate.
    source_frame_count: int | None = None
    frame_stride: int = 1


@dataclass(frozen=True)
class FramePacket:
    index: int
    time: float
    time_source: TimeSource
    frame_bgr: object


def _cv2():
    try:
        import cv2
    except ImportError as exc:
        raise VideoError("OpenCV is not installed.") from exc
    return cv2


def validate_video_path(value: str | Path) -> Path:
    path = Path(value).expanduser()
    if path.suffix.lower() not in {".mp4", ".mov"}:
        raise VideoError("Only one MP4 or MOV video is supported.")
    if not path.is_file():
        raise VideoError(f"Video file does not exist: {path}")
    return path.resolve()


def _count(value: float) -> int | None:
    return int(round(value)) if math.isfinite(value) and value > 0 else None


def _validate_decode_completion(
    decoded_frame_count: int,
    metadata_frame_count: int | None,
) -> None:
    if decoded_frame_count <= 0:
        raise VideoError("No frames were decoded.")
    if (
        metadata_frame_count is not None
        and decoded_frame_count < metadata_frame_count * MINIMUM_DECODE_COMPLETION_RATIO
    ):
        raise VideoError(
            "Video decoding stopped before the expected end "
            f"({decoded_frame_count} of {metadata_frame_count} frames).",
        )


def probe_video(value: str | Path) -> VideoInfo:
    cv2 = _cv2()
    path = validate_video_path(value)
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise VideoError("The video codec cannot be decoded.")
    fps_raw = float(capture.get(cv2.CAP_PROP_FPS))
    fps = fps_raw if valid_fps(fps_raw) else None
    width = int(round(capture.get(cv2.CAP_PROP_FRAME_WIDTH)))
    height = int(round(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    frame_count = _count(float(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    ok, frame = capture.read()
    capture.release()
    if not ok or frame is None or width <= 0 or height <= 0:
        raise VideoError("The video is empty or unreadable.")
    duration = frame_count / fps if frame_count and fps else None
    return VideoInfo(path, width, height, fps, frame_count, None, duration)


class StreamingVideoReader:
    def __init__(self, value: str | Path, frame_stride: int = 1):
        if (
            not isinstance(frame_stride, int)
            or isinstance(frame_stride, bool)
            or frame_stride < 1
        ):
            raise VideoError("The analysis frame stride must be a positive integer.")
        self.info = probe_video(value)
        self.frame_stride = frame_stride
        # Frames handed to the detector. Every decoder frame is still read so
        # timestamps stay monotonic and truncated files are still detected.
        self.decoded_frame_count = 0
        self.source_frame_count = 0
        self.last_time = 0.0
        self.last_interval = 1.0 / self.info.fps if self.info.fps else None
        self.sources: set[TimeSource] = set()

    def __iter__(self) -> Iterator[FramePacket]:
        cv2 = _cv2()
        capture = cv2.VideoCapture(str(self.info.path))
        if not capture.isOpened():
            raise VideoError("The video cannot be reopened for analysis.")
        resolver = TimestampResolver(self.info.fps)
        source_index = 0
        index = 0
        try:
            while True:
                ok, frame = capture.read()
                if not ok or frame is None:
                    break
                timestamp = resolver.resolve(source_index, capture.get(cv2.CAP_PROP_POS_MSEC))
                self.source_frame_count = source_index + 1
                if source_index % self.frame_stride == 0:
                    if index and timestamp.seconds > self.last_time:
                        self.last_interval = (timestamp.seconds - self.last_time) / self.frame_stride
                    self.decoded_frame_count = index + 1
                    self.last_time = timestamp.seconds
                    self.sources.add(timestamp.source)
                    yield FramePacket(index, timestamp.seconds, timestamp.source, frame)
                    index += 1
                source_index += 1
        finally:
            capture.release()
        _validate_decode_completion(
            self.source_frame_count,
            self.info.metadata_frame_count,
        )

    def final_info(self) -> VideoInfo:
        return replace(
            self.info,
            decoded_frame_count=self.decoded_frame_count,
            source_frame_count=self.source_frame_count,
            frame_stride=self.frame_stride,
            duration=self.last_time + (self.last_interval or 0.0),
            time_source_summary=",".join(sorted(self.sources)),
        )
