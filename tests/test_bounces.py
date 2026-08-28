import unittest

from ttcut_worker.blurball_bounce import detect_blurball_bounce_frames
from ttcut_worker.types import TrajectoryPoint


def trajectory_with_reversal():
    points = []
    before_y = [100, 105, 110, 115, 120, 125]
    after_y = [125, 118, 111, 104, 97, 90]
    for frame, y in enumerate(before_y):
        points.append(TrajectoryPoint(frame, frame / 30.0, 1, 300, y, "blurball", 1.0))
    for offset, y in enumerate(after_y[1:], start=1):
        frame = 5 + offset
        points.append(TrajectoryPoint(frame, frame / 30.0, 1, 300, y, "blurball", 1.0))
    return points


class BounceTests(unittest.TestCase):
    def test_trajectory_only_detection_does_not_require_calibration(self):
        detected = detect_blurball_bounce_frames(trajectory_with_reversal())
        self.assertEqual(detected, [5])


if __name__ == "__main__":
    unittest.main()
