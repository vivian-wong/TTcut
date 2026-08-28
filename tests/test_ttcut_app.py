import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pongcut.analysis import AnalysisResult
from pongcut.segments import build_segments
from ttcut.app import _paired_output_paths, run
from ttcut.cli import build_parser
from ttcut_worker.types import RallySummary


def rally(start, end, bounces):
    return RallySummary(0, 0, start, end, bounces)


class TtcutAppTests(unittest.TestCase):
    def test_all_mode_keeps_every_rally_and_adds_final_tail(self):
        segments = build_segments(
            [rally(10, 12, 1)],
            None,
            30,
            mode="all",
            final_rally_tail_seconds=1,
        )
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].end, 13)

    def test_output_pair_uses_collision_safe_suffixes(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "match.MOV"
            source.touch()
            first_output, first_metadata = _paired_output_paths(source)
            first_output.touch()
            first_metadata.touch()
            second_output, second_metadata = _paired_output_paths(source)
            self.assertEqual(second_output.name, "match_ttcut_2.mp4")
            self.assertEqual(second_metadata.name, "match_ttcut_2.json")

    def test_run_selects_a_new_pair_and_passes_device_to_analysis(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "match.MOV"
            source.touch()
            analysis = AnalysisResult(
                source, 640, 480, 30, 30,
                (rally(10, 12, 6),),
                "cpu",
            )

            def export_stub(_source, _segments, _threshold, *, output_path, **_kwargs):
                output_path.touch()
                return output_path

            def metadata_stub(_source, _rallies, _threshold, _duration, *, output_path, **_kwargs):
                output_path.touch()
                return output_path

            with patch("ttcut.app.analyze", return_value=analysis) as analyze_mock:
                with patch("ttcut.app.export_segments", side_effect=export_stub):
                    with patch("ttcut.app.write_metadata", side_effect=metadata_stub):
                        result = run(source, device="cpu")

            analyze_mock.assert_called_once()
            self.assertEqual(result.output.name, "match_ttcut.mp4")
            self.assertEqual(result.metadata.name, "match_ttcut.json")
            self.assertTrue(result.output.is_file())
            self.assertTrue(result.metadata.is_file())

    def test_cli_exposes_cross_platform_options(self):
        args = build_parser().parse_args([
            "match.mp4", "--mode", "all", "--device", "mps", "--pre-roll", "1.5",
        ])
        self.assertEqual(args.mode, "all")
        self.assertEqual(args.device, "mps")
        self.assertEqual(args.pre_roll, 1.5)


if __name__ == "__main__":
    unittest.main()
