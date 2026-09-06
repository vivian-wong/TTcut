from __future__ import annotations

import pytest

from ttcut_worker.errors import VideoError
from ttcut_worker.video import _validate_decode_completion


def test_materially_truncated_decode_is_not_reported_as_a_valid_short_video() -> None:
    with pytest.raises(VideoError, match=r"21 of 18624 frames") as error:
        _validate_decode_completion(21, 18_624)

    assert error.value.code == "VIDEO_UNREADABLE"


@pytest.mark.parametrize(
    ("decoded_frame_count", "metadata_frame_count"),
    [(90, 100), (100, 100), (3, None)],
)
def test_complete_or_unknown_length_decode_is_accepted(
    decoded_frame_count: int,
    metadata_frame_count: int | None,
) -> None:
    _validate_decode_completion(decoded_frame_count, metadata_frame_count)


@pytest.mark.parametrize(
    ("fps", "expected"),
    [
        (None, 1), (24.0, 1), (25.0, 1), (29.97, 1), (30.0, 1), (40.0, 1),
        (50.0, 2), (59.94, 2), (60.0, 2), (120.0, 4), (240.0, 8),
    ],
)
def test_analysis_frame_stride_targets_the_tuned_detector_frame_rate(
    fps: float | None,
    expected: int,
) -> None:
    from ttcut_worker.video import analysis_frame_stride

    assert analysis_frame_stride(fps) == expected


def test_analysis_frame_stride_never_drops_below_the_minimum_frame_rate() -> None:
    from ttcut_worker.video import MINIMUM_ANALYSIS_FPS, analysis_frame_stride

    for fps in (35.0, 45.0, 50.0, 60.0, 75.0, 90.0, 120.0):
        assert fps / analysis_frame_stride(fps) >= MINIMUM_ANALYSIS_FPS


def test_streaming_reader_samples_every_nth_frame_and_validates_the_whole_source(monkeypatch):
    import numpy as np

    import ttcut_worker.video as video

    frames = [np.full((2, 2, 3), index, dtype=np.uint8) for index in range(10)]

    class FakeCapture:
        def __init__(self):
            self.position = 0

        def isOpened(self):
            return True

        def release(self):
            return None

        def get(self, prop):
            import cv2

            if prop == cv2.CAP_PROP_FPS:
                return 60.0
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return len(frames)
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 2
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 2
            if prop == cv2.CAP_PROP_POS_MSEC:
                return max(0, self.position - 1) / 60.0 * 1000.0
            return 0

        def read(self):
            if self.position >= len(frames):
                return False, None
            frame = frames[self.position]
            self.position += 1
            return True, frame

    import cv2

    monkeypatch.setattr(cv2, "VideoCapture", lambda _path: FakeCapture())
    monkeypatch.setattr(video, "validate_video_path", lambda value: video.Path(value))

    reader = video.StreamingVideoReader("match.mp4", frame_stride=2)
    packets = list(reader)
    info = reader.final_info()

    assert [packet.index for packet in packets] == [0, 1, 2, 3, 4]
    assert info.decoded_frame_count == 5
    assert info.source_frame_count == 10
    assert info.frame_stride == 2


def test_streaming_reader_rejects_a_non_positive_frame_stride(monkeypatch):
    import ttcut_worker.video as video

    monkeypatch.setattr(video, "probe_video", lambda value: None)
    with pytest.raises(VideoError):
        video.StreamingVideoReader("match.mp4", frame_stride=0)
