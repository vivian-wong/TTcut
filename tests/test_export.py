import unittest

from pongcut.export import _fps_argument, build_filter_graph
from pongcut.segments import ClipSegment


class ExportTests(unittest.TestCase):
    def test_output_frame_rate_uses_input_rate(self):
        self.assertEqual(_fps_argument(29.9700299700), "30000/1001")
        self.assertEqual(_fps_argument(30.0), "30")

    def test_single_video_graph_with_audio(self):
        graph, maps = build_filter_graph([ClipSegment(1, 4, 1)], True)
        self.assertIn("[0:v:0]trim=start=1.000000:end=4.000000", graph)
        self.assertIn("[0:a:0]atrim=start=1.000000:end=4.000000", graph)
        self.assertEqual(maps, ("-map", "[vout]", "-map", "[aout]"))

    def test_multi_video_graph_without_audio(self):
        graph, maps = build_filter_graph(
            [ClipSegment(1, 2, 1), ClipSegment(5, 7, 1)],
            False,
        )
        self.assertIn("concat=n=2:v=1:a=0[vout]", graph)
        self.assertNotIn("[aout]", graph)
        self.assertEqual(maps, ("-map", "[vout]"))


if __name__ == "__main__":
    unittest.main()
