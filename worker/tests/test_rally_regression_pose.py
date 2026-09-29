"""Accuracy guard for the pose-augmented segmenter on IMG_4833.MOV.

Same cached trajectory and ground truth as test_rally_regression.py, plus the players' pose
signals. Regenerate the pose fixture with scripts/pose_signals.py.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from rally_eval import metrics
from ttcut_worker.calibration import TableCalibration
from ttcut_worker.pose import PoseSignals
from ttcut_worker.rallies import group_rallies
from ttcut_worker.rally_params import POSE_RALLY_PARAMS
from ttcut_worker.table_geometry import resolve_net_geometry
from ttcut_worker.types import TrajectoryPoint

FIXTURES = Path(__file__).parent / "fixtures" / "rally"
# Two points Vivian checked by eye (2026-09-28) that the ball-only segmenter misses: a rally
# where the near player hides the ball, and a serve tossed and never struck, which loses the
# point without the ball ever touching the table.
HUMAN_VERIFIED_POINTS = {"gt008 hidden ball": 7, "gt097 toss, no strike": 96}


@pytest.fixture(scope="module")
def prediction():
    meta = json.loads((FIXTURES / "IMG_4833.meta.json").read_text())
    data = np.load(FIXTURES / "IMG_4833.trajectory.npz")
    points = [
        TrajectoryPoint(frame=int(f), time=float(t), visibility=int(v), x=int(x), y=int(y),
                        source="blurball" if v else "missing", confidence=float(c))
        for f, t, v, x, y, c in zip(data["frame"], data["time"], data["visibility"],
                                    data["x"], data["y"], data["confidence"])
    ]
    calibration = TableCalibration.from_points(
        meta["calibration"]["video_width"], meta["calibration"]["video_height"],
        meta["calibration"]["points"])
    rallies = group_rallies(
        meta["bounce_frames"], points,
        calibration=calibration, net_geometry=resolve_net_geometry(calibration),
        params=POSE_RALLY_PARAMS, duration_seconds=meta["duration_seconds"],
        pose=PoseSignals.load(FIXTURES / "IMG_4833.pose.npz"),
    )
    truth = json.loads((FIXTURES / "IMG_4833.gt.json").read_text())
    return (
        [(r.start_time, r.end_time) for r in rallies],
        [(r["rally_start_seconds"], r["rally_end_seconds"]) for r in truth["rallies"]],
        float(truth["source_duration_seconds"]),
    )


def test_no_rally_is_missed(prediction):
    predicted, truth, _ = prediction
    assert metrics.structure(predicted, truth)["misses"] == 0


def test_the_points_the_ball_cannot_see_are_found(prediction):
    predicted, truth, _ = prediction
    for name, index in HUMAN_VERIFIED_POINTS.items():
        start, end = truth[index]
        overlap = max((min(end, b) - max(start, a) for a, b in predicted), default=0.0)
        assert overlap > 1.0, f"{name} ({start:.1f}s) is not in any clip"


def test_recall_does_not_cost_the_frame_iou(prediction):
    predicted, truth, duration = prediction
    # fitted 0.8284 whole-video, 0.8266 held-out; the ball-only floor is 0.79
    assert metrics.frame_scores(predicted, truth, duration)["iou"] >= 0.80


def test_every_rally_is_matched_at_half_overlap(prediction):
    predicted, truth, _ = prediction
    hits = sum(1 for _, _, value in metrics.match(predicted, truth) if value >= 0.5)
    assert hits >= 105, f"only {hits}/{len(truth)} matched at tIoU 0.5"


def test_junk_clips_stay_bounded(prediction):
    predicted, truth, _ = prediction
    structure = metrics.structure(predicted, truth)
    # 10 at fit time, up from 6 ball-only: the recall bias's price, and a junk clip is
    # deleted in a second. Much more than this means the bias has drifted.
    assert structure["false_positives"] <= 12
    assert structure["merges"] <= 4
