import unittest

from pongcut.errors import NoRalliesError
from pongcut.segments import build_segments
from ttcut_worker.types import RallySummary


def rally(start, end, bounces):
    return RallySummary(0, 0, start, end, bounces)


class SegmentTests(unittest.TestCase):
    def test_default_threshold_one_keeps_two_bounce_rally(self):
        segments = build_segments([rally(10, 12, 2)], 1, 30)
        self.assertEqual(len(segments), 1)
        self.assertAlmostEqual(segments[0].start, 9.5)
        self.assertAlmostEqual(segments[0].end, 12.0)

    def test_threshold_is_strict(self):
        with self.assertRaises(NoRalliesError):
            build_segments([rally(10, 12, 3)], 3, 30)

    def test_nearby_rallies_merge(self):
        segments = build_segments([rally(10, 12, 4), rally(15, 17, 4)], 3, 30)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].rally_count, 2)

    def test_output_is_clamped_to_video(self):
        segments = build_segments([rally(-0.25, 30, 2)], 1, 30)
        self.assertEqual(segments[0].start, 0)
        self.assertEqual(segments[0].end, 30)

    def test_padding_can_be_read_from_simple_config(self):
        segments = build_segments(
            [rally(10, 12, 2)],
            1,
            30,
            pre_roll_seconds=3,
            post_roll_seconds=1,
        )
        self.assertAlmostEqual(segments[0].start, 7.0)
        self.assertAlmostEqual(segments[0].end, 13.0)


if __name__ == "__main__":
    unittest.main()
