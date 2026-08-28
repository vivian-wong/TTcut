import unittest

from pongcut.cli import build_parser


class CliTests(unittest.TestCase):
    def test_default_threshold_is_one(self):
        args = build_parser().parse_args(["match.mp4"])
        self.assertEqual(args.threshold, 1)

    def test_threshold_choices(self):
        self.assertEqual(build_parser().parse_args(["match.mp4", "3"]).threshold, 3)
        self.assertEqual(build_parser().parse_args(["match.mp4", "5"]).threshold, 5)
        with self.assertRaises(SystemExit):
            build_parser().parse_args(["match.mp4", "2"])


if __name__ == "__main__":
    unittest.main()
