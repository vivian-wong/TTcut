import tempfile
import unittest
from pathlib import Path

from bettercut import build_parser, load_config, output_paths


class BettercutTests(unittest.TestCase):
    def test_only_video_path_is_required(self):
        args = build_parser().parse_args(["--video_path", "match.MOV"])
        self.assertEqual(args.video_path, Path("match.MOV"))

    def test_default_config_uses_current_padding(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "missing.json"
            self.assertEqual(load_config(config), {
                "pre_roll_seconds": 0.5,
                "post_roll_seconds": 0.0,
            })

    def test_config_only_changes_padding(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.json"
            config.write_text(
                '{"pre_roll_seconds": 3, "post_roll_seconds": 1}',
                encoding="utf-8",
            )
            self.assertEqual(load_config(config), {
                "pre_roll_seconds": 3.0,
                "post_roll_seconds": 1.0,
            })

    def test_output_names_are_next_to_input(self):
        output, metadata = output_paths("/tmp/match.MOV")
        self.assertEqual(output.name, "match_bettercut.mp4")
        self.assertEqual(metadata.name, "match_bettercut.json")


if __name__ == "__main__":
    unittest.main()
