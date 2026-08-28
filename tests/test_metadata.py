import json
import tempfile
import unittest
from pathlib import Path

from pongcut.metadata import build_metadata, write_metadata
from ttcut_worker.types import RallySummary


def rally(start, end, bounces):
    return RallySummary(0, 0, start, end, bounces)


class MetadataTests(unittest.TestCase):
    def test_metadata_contains_detected_and_padded_times(self):
        metadata = build_metadata(
            "match.MOV",
            [rally(10, 12, 2)],
            1,
            30,
        )
        record = metadata["rallies"][0]
        self.assertEqual(record["bounce_count"], 2)
        self.assertAlmostEqual(record["rally_start_seconds"], 10)
        self.assertAlmostEqual(record["rally_end_seconds"], 12)
        self.assertAlmostEqual(record["clip_start_seconds"], 9.5)
        self.assertAlmostEqual(record["clip_end_seconds"], 12)
        self.assertEqual(record["clip_start"], "00:00:09.500")
        self.assertEqual(record["clip_end"], "00:00:12.000")
        self.assertAlmostEqual(record["before_seconds"], 0.5)
        self.assertAlmostEqual(record["after_seconds"], 0.0)

    def test_metadata_is_written_as_json(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "match.MOV"
            source.touch()
            output = write_metadata(source, [rally(10, 12, 2)], 1, 30)
            self.assertEqual(output.name, "match_ttcut_gt1.json")
            with output.open(encoding="utf-8") as handle:
                payload = json.load(handle)
            self.assertEqual(payload["rallies"][0]["bounce_count"], 2)

    def test_metadata_records_custom_padding(self):
        metadata = build_metadata(
            "match.MOV",
            [rally(10, 12, 2)],
            1,
            30,
            pre_roll_seconds=3,
            post_roll_seconds=1,
        )
        record = metadata["rallies"][0]
        self.assertEqual(metadata["pre_roll_seconds"], 3.0)
        self.assertEqual(metadata["post_roll_seconds"], 1.0)
        self.assertEqual(record["clip_start_seconds"], 7.0)
        self.assertEqual(record["clip_end_seconds"], 13.0)


if __name__ == "__main__":
    unittest.main()
