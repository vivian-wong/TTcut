from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ttcut_worker import calibration_worker
from ttcut_worker import table_analyze
from ttcut_worker.calibration import TableCalibration
from ttcut_worker.rallies import group_rallies
from ttcut_worker.table_analyze import _order_corners, _select_coherent_corner_pair
from ttcut_worker.types import TrajectoryPoint
from ttcut_worker.video import VideoInfo
from ttcut_worker.worker import analyze, validate_request


def calibration() -> TableCalibration:
    return TableCalibration.from_points(274, 153, [[0, 0], [273, 0], [273, 152], [0, 152]])


def point(frame: int, time: float) -> TrajectoryPoint:
    return TrajectoryPoint(frame, time, 1, 100, 20, "blurball", 1.0)


def valid_request() -> dict:
    return {
        "schema_version": 1,
        "task_id": "22222222-2222-4222-8222-222222222222",
        "video_path": "match.mp4",
        "device": "cpu",
        "video_metadata": {
            "duration_seconds": 10.0,
            "fps": 30.0,
            "frame_count": 300,
            "variable_frame_rate": False,
        },
        "calibration_choice": {
            "method": "manual",
            "calibration": {
                "video_width": 1280,
                "video_height": 720,
                "points": {
                    "top_left": [695, 303],
                    "top_right": [934, 315],
                    "bottom_right": [831, 413],
                    "bottom_left": [466, 381],
                },
            },
        },
    }


def test_rally_gap_is_inclusive_and_singletons_are_ignored():
    points = [point(0, 0.0), point(1, 3.0), point(2, 6.001), point(3, 10.0), point(4, 12.0)]
    rallies = group_rallies([0, 1, 2, 3, 4], points)
    assert [(item.start_time, item.end_time, item.bounce_count) for item in rallies] == [
        (0.0, 3.0, 2),
        (10.0, 12.0, 2),
    ]


def test_automatic_corners_are_ordered_by_image_geometry():
    fixed_points = np.zeros((13, 3), dtype=np.float64)
    fixed_points[0, :2] = [277.9, 300.0]
    fixed_points[1, :2] = [829.9, 425.4]
    fixed_points[4, :2] = [468.3, 391.6]
    fixed_points[5, :2] = [695.5, 312.9]
    assert _order_corners(fixed_points) == {
        "top_left": [277.9, 300.0], "top_right": [695.5, 312.9],
        "bottom_right": [829.9, 425.4], "bottom_left": [468.3, 391.6],
    }


def test_automatic_calibration_selects_two_coherent_samples():
    def prediction(label, offset, valid=True):
        points = np.zeros((13, 2), dtype=np.float64)
        points[0] = [100 + offset, 100]
        points[1] = [300 + offset, 300]
        points[4] = [100 + offset, 300]
        points[5] = [300 + offset, 100]
        if not valid:
            points[5] = points[0]
        return {"label": label, "points": points, "valid": np.ones(13, dtype=bool)}

    assert _select_coherent_corner_pair(
        [prediction("first", 0), prediction("25_percent", 4), prediction("50_percent", 0, valid=False)],
        640,
        360,
    ) == (0, 1)


def test_worker_request_rejects_unknown_fields_and_retired_profile():
    request = valid_request()
    request["ball_model_profile"] = "tracknet_v1"
    try:
        validate_request(request)
    except Exception as exc:
        assert "schema" in str(exc).lower()
    else:
        raise AssertionError("a retired model profile must be rejected")


def test_worker_request_accepts_mov_and_precalibrated_diagnostics():
    request = valid_request()
    request["video_path"] = "IMG_0070.MOV"
    request["calibration_choice"] = {
        "method": "precalibrated",
        "calibration": valid_request()["calibration_choice"]["calibration"],
        "table_analysis": {"schema_version": 1, "diagnostic": "preserved"},
    }
    assert validate_request(request) is request


def test_worker_request_validates_the_optional_blurball_threshold():
    request = valid_request()
    request["blurball_confidence_threshold"] = 0.55
    assert validate_request(request) is request

    request["blurball_confidence_threshold"] = 0.99
    try:
        validate_request(request)
    except Exception as exc:
        assert "invalid" in str(exc).lower()
    else:
        raise AssertionError("an out-of-range BlurBall threshold must be rejected")


def test_calibration_worker_runs_table_model(monkeypatch):
    request = valid_request()
    request["calibration_choice"] = {"method": "automatic"}
    progress = []

    def fake_analyze_table(video_path, weight_path, device, metadata, callback):
        callback("table_sampling", 5, 5)
        progress.append((video_path, weight_path, device, metadata))
        return calibration(), {"schema_version": 1, "diagnostic": "five-frame"}

    monkeypatch.setenv("TTCUT_TABLE_ANALYZE_WEIGHTS", "table.pt")
    monkeypatch.setattr(calibration_worker, "analyze_table", fake_analyze_table)
    result = calibration_worker.calibrate(request)
    assert progress == [(request["video_path"], "table.pt", "cpu", request["video_metadata"])]
    assert result["calibration"]["video_width"] == 274


def test_table_model_uses_cpu_for_mps_calibration(monkeypatch, tmp_path):
    weight_path = tmp_path / "table.pt"
    weight_path.write_bytes(b"checkpoint")
    captured = {}

    class FakeModel:
        def load_state_dict(self, state, strict=True):
            captured["state"] = state
            captured["strict"] = strict

        def to(self, device):
            captured["device"] = device
            return self

        def eval(self):
            return self

    monkeypatch.setattr(table_analyze.torch, "load", lambda *args, **kwargs: {"model_state_dict": {}})
    monkeypatch.setattr(table_analyze, "FixedTableModel", FakeModel)
    monkeypatch.setattr(table_analyze, "resolve_device", lambda _requested: SimpleNamespace(type="mps"))

    _model, device, _identifier = table_analyze._load_model(weight_path, "mps")

    assert device.type == "cpu"
    assert captured["device"].type == "cpu"
    assert captured["strict"] is True


def test_worker_uses_requested_blurball_threshold_and_records_it(monkeypatch):
    captured = {}

    class FakeBlurBallPredictor:
        def __init__(self, loaded, confidence_threshold=0.7):
            captured["loaded"] = loaded
            captured["confidence_threshold"] = confidence_threshold

        def predict(self, video_path, progress_callback=None, analysis_roi=None, frame_stride=1):
            captured["roi"] = analysis_roi
            points = [TrajectoryPoint(i, i * 0.1, 1, 640, 360, "blurball", 1.0) for i in range(6)]
            return points, VideoInfo(Path(video_path), 1280, 720, 10.0, 6, 6, 0.6), SimpleNamespace(
                model_width=512, model_height=288, confidence_threshold=captured["confidence_threshold"],
                step=3, maximum_displacement_pixels=100.0,
            )

    fake_loaded = SimpleNamespace(component_version="1.0.0")
    monkeypatch.setenv("TTCUT_BLURBALL_WEIGHTS", "blurball.pt")
    monkeypatch.setattr("ttcut_worker.worker.load_blurball", lambda path, device: captured.update(weight_path=path, device=device) or fake_loaded)
    monkeypatch.setattr("ttcut_worker.worker.BlurBallPredictor", FakeBlurBallPredictor)
    monkeypatch.setattr("ttcut_worker.worker.detect_blurball_bounce_frames", lambda points, calibration: [0, 5])

    request = valid_request()
    request["blurball_confidence_threshold"] = 0.55
    result = analyze(request)
    assert captured["loaded"] is fake_loaded
    assert captured["weight_path"] == "blurball.pt"
    assert captured["device"] == "cpu"
    assert captured["confidence_threshold"] == 0.55
    assert captured["roi"].source_width == 1280
    assert result["rallies"][0]["bounce_count"] == 2
    assert result["bounce_times_seconds"] == [0.0, 0.5]
    assert result["model_provenance"]["profile"] == "blurball_v1"
    assert result["model_provenance"]["detection"] == {
        "confidence_threshold": 0.55, "step": 3,
        "maximum_displacement_pixels": 100.0, "landing_region": "expanded_table",
        "tracking_region": "table_column", "frame_stride": 1,
    }


def test_worker_two_stage_uses_separate_thresholds_and_only_refinement_results(monkeypatch):
    captured = {"predict": [], "predict_intervals": []}

    class FakeBlurBallPredictor:
        def __init__(self, loaded, confidence_threshold=0.7):
            captured.setdefault("thresholds", []).append(confidence_threshold)
            self.confidence_threshold = confidence_threshold

        def predict(self, video_path, progress_callback=None, analysis_roi=None, frame_stride=1):
            captured["predict"].append(self.confidence_threshold)
            points = [point(0, 1.0), point(1, 2.0), point(2, 3.0), point(3, 4.0)]
            return points, VideoInfo(Path(video_path), 1280, 720, 1.0, 4, 4, 5.0), SimpleNamespace(
                model_width=512, model_height=288, confidence_threshold=self.confidence_threshold,
                step=3, maximum_displacement_pixels=100.0,
            )

        def predict_intervals(self, video_path, intervals, progress_callback=None, analysis_roi=None, confidence_threshold=None, frame_stride=1):
            captured["predict_intervals"].append((tuple(intervals), confidence_threshold))
            points = [point(1, 2.0), point(2, 3.0)]
            return points, VideoInfo(Path(video_path), 1280, 720, 1.0, 4, 4, 5.0), SimpleNamespace(
                model_width=512, model_height=288, confidence_threshold=confidence_threshold,
                step=1, maximum_displacement_pixels=100.0,
            )

    fake_loaded = SimpleNamespace(component_version="1.0.0")
    monkeypatch.setenv("TTCUT_BLURBALL_WEIGHTS", "blurball.pt")
    monkeypatch.setattr("ttcut_worker.worker.load_blurball", lambda path, device: fake_loaded)
    monkeypatch.setattr("ttcut_worker.worker.BlurBallPredictor", FakeBlurBallPredictor)
    monkeypatch.setattr("ttcut_worker.worker.detect_blurball_bounce_frames", lambda points, calibration: [0, 3] if len(points) == 4 else [1, 2])

    request = valid_request()
    request["schema_version"] = 2
    request.pop("blurball_confidence_threshold", None)
    request["analysis"] = {
        "mode": "two_stage",
        "stage1_confidence_threshold": 0.3,
        "stage2_confidence_threshold": 0.7,
    }
    result = analyze(request)

    assert captured["predict"] == [0.3]
    assert captured["predict_intervals"] == [(((0.25, 4.75),), 0.7)]
    assert result["bounce_times_seconds"] == [2.0, 3.0]
    assert result["rallies"][0]["bounce_count"] == 2
    assert result["model_provenance"]["analysis"]["schema_version"] == 2
    assert result["model_provenance"]["analysis"]["mode"] == "two_stage"
    assert [stage["confidence_threshold"] for stage in result["model_provenance"]["analysis"]["stages"]] == [0.3, 0.7]
    assert result["model_provenance"]["detection"]["step"] == 1


def test_worker_two_stage_with_no_candidate_rallies_returns_empty_result(monkeypatch):
    calls = {"refine": 0}

    class FakeBlurBallPredictor:
        def __init__(self, loaded, confidence_threshold=0.7):
            self.confidence_threshold = confidence_threshold

        def predict(self, video_path, progress_callback=None, analysis_roi=None, frame_stride=1):
            points = [point(0, 1.0), point(1, 2.0)]
            return points, VideoInfo(Path(video_path), 1280, 720, 1.0, 2, 2, 3.0), SimpleNamespace(
                model_width=512, model_height=288, confidence_threshold=self.confidence_threshold,
                step=3, maximum_displacement_pixels=100.0,
            )

        def predict_intervals(self, *args, **kwargs):
            calls["refine"] += 1
            raise AssertionError("stage two must be skipped when stage one has no rallies")

    fake_loaded = SimpleNamespace(component_version="1.0.0")
    monkeypatch.setenv("TTCUT_BLURBALL_WEIGHTS", "blurball.pt")
    monkeypatch.setattr("ttcut_worker.worker.load_blurball", lambda path, device: fake_loaded)
    monkeypatch.setattr("ttcut_worker.worker.BlurBallPredictor", FakeBlurBallPredictor)
    monkeypatch.setattr("ttcut_worker.worker.detect_blurball_bounce_frames", lambda points, calibration: [])

    request = valid_request()
    request["schema_version"] = 2
    request.pop("blurball_confidence_threshold", None)
    request["analysis"] = {
        "mode": "two_stage",
        "stage1_confidence_threshold": 0.3,
        "stage2_confidence_threshold": 0.7,
    }
    result = analyze(request)

    assert calls["refine"] == 0
    assert result["bounce_times_seconds"] == []
    assert result["rallies"] == []


def test_worker_records_how_the_rallies_were_segmented(monkeypatch):
    """A real result must carry segmentation provenance matching the strict zod schema."""
    from ttcut_worker.rally_params import DEFAULT_RALLY_PARAMS

    class FakeBlurBallPredictor:
        def __init__(self, loaded, confidence_threshold=0.5):
            self.confidence_threshold = confidence_threshold

        def predict(self, video_path, progress_callback=None, analysis_roi=None, frame_stride=1):
            points = [point(index, index * 0.5) for index in range(4)]
            return points, VideoInfo(Path(video_path), 1280, 720, 30.0, 4, 4, 10.0), SimpleNamespace(
                model_width=512, model_height=288, confidence_threshold=self.confidence_threshold,
                step=3, maximum_displacement_pixels=100.0,
            )

    monkeypatch.setenv("TTCUT_BLURBALL_WEIGHTS", "blurball.pt")
    monkeypatch.delenv("TTCUT_POSE_EXTRACTOR", raising=False)
    monkeypatch.setattr("ttcut_worker.worker.load_blurball",
                        lambda path, device: SimpleNamespace(component_version="1.0.0"))
    monkeypatch.setattr("ttcut_worker.worker.BlurBallPredictor", FakeBlurBallPredictor)
    monkeypatch.setattr("ttcut_worker.worker.detect_blurball_bounce_frames",
                        lambda points, calibration: [0, 3])

    result = analyze(valid_request())
    segmentation = result["model_provenance"]["analysis"]["segmentation"]
    assert segmentation["player_pose"] is False
    assert segmentation["version"] == 2
    assert segmentation["net_axis"] in ("length", "width")
    assert segmentation["net_geometry_source"] in ("keypoints", "aspect")
    assert segmentation["lead_in_seconds"] == DEFAULT_RALLY_PARAMS.lead_in_seconds
    assert segmentation["lead_out_seconds"] == DEFAULT_RALLY_PARAMS.lead_out_seconds
    # every declared key is in the contract, and no extra key is emitted (the schema is strict)
    assert set(segmentation) == {
        "version", "net_axis", "net_geometry_source",
        "min_play_seconds", "min_gap_seconds", "lead_in_seconds", "lead_out_seconds",
        "player_pose",
    }


def _fake_full_analysis(monkeypatch):
    class FakeBlurBallPredictor:
        def __init__(self, loaded, confidence_threshold=0.5):
            self.confidence_threshold = confidence_threshold

        def predict(self, video_path, progress_callback=None, analysis_roi=None, frame_stride=1):
            points = [point(index, index * 0.5) for index in range(4)]
            return points, VideoInfo(Path(video_path), 1280, 720, 30.0, 4, 4, 10.0), SimpleNamespace(
                model_width=512, model_height=288, confidence_threshold=self.confidence_threshold,
                step=3, maximum_displacement_pixels=100.0,
            )

    monkeypatch.setenv("TTCUT_BLURBALL_WEIGHTS", "blurball.pt")
    monkeypatch.setenv("TTCUT_POSE_EXTRACTOR", "/bin/extract_pose")
    monkeypatch.setattr("ttcut_worker.worker.load_blurball",
                        lambda path, device: SimpleNamespace(component_version="1.0.0"))
    monkeypatch.setattr("ttcut_worker.worker.BlurBallPredictor", FakeBlurBallPredictor)
    monkeypatch.setattr("ttcut_worker.worker.detect_blurball_bounce_frames",
                        lambda points, calibration: [0, 3])


def test_worker_segments_with_player_pose_when_the_extractor_works(monkeypatch):
    import numpy as np

    from ttcut_worker.pose import PoseSignals
    from ttcut_worker.rally_params import POSE_RALLY_PARAMS

    _fake_full_analysis(monkeypatch)
    used = {}

    def fake_extract(executable, video_path, calibration, net_geometry, duration, progress):
        used["executable"] = executable
        times = np.arange(0.0, 2.0, 0.1)
        busy = np.full((len(times), 2), 3.0)
        return PoseSignals(times, busy, busy, busy * 0, np.ones((len(times), 2)))

    monkeypatch.setattr("ttcut_worker.worker.extract_pose_signals", fake_extract)
    result = analyze(valid_request())
    segmentation = result["model_provenance"]["analysis"]["segmentation"]
    assert used["executable"] == "/bin/extract_pose"
    assert segmentation["player_pose"] is True
    assert segmentation["lead_out_seconds"] == POSE_RALLY_PARAMS.lead_out_seconds


def test_worker_falls_back_to_the_ball_alone_when_pose_fails(monkeypatch, capsys):
    from ttcut_worker.pose import PoseUnavailable
    from ttcut_worker.rally_params import DEFAULT_RALLY_PARAMS

    _fake_full_analysis(monkeypatch)

    def failing_extract(*args, **kwargs):
        raise PoseUnavailable("pose extractor not found")

    monkeypatch.setattr("ttcut_worker.worker.extract_pose_signals", failing_extract)
    result = analyze(valid_request())
    segmentation = result["model_provenance"]["analysis"]["segmentation"]
    assert segmentation["player_pose"] is False
    assert segmentation["lead_out_seconds"] == DEFAULT_RALLY_PARAMS.lead_out_seconds
    assert "pose unavailable" in capsys.readouterr().err


def test_a_precalibrated_run_uses_the_table_step_s_net_axis(monkeypatch):
    # The app finds the table first and hands its analysis over; the net axis recovered there
    # must reach the segmenter instead of being re-guessed from the outline's aspect.
    from ttcut_worker import worker as worker_module

    seen = {}

    class Stop(Exception):
        pass

    def fake_resolve(calibration_value, table_analysis):
        seen["table_analysis"] = table_analysis
        raise Stop

    monkeypatch.setattr(worker_module, "resolve_net_geometry", fake_resolve)
    request = valid_request()
    analysis = {"schema_version": 1, "table_recovery": {"method": "net_sides_half", "net_error_cm": 6.3, "net_axis": "length"}}
    request["calibration_choice"] = {
        "method": "precalibrated",
        "calibration": valid_request()["calibration_choice"]["calibration"],
        "table_analysis": analysis,
    }
    try:
        analyze(request)
    except Stop:
        pass
    assert seen["table_analysis"] is analysis
