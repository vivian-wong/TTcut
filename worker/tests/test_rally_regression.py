"""End-to-end accuracy guard for the rally segmenter.

Runs the shipped `group_rallies` over a cached BlurBall trajectory from IMG_4833.MOV and
scores it against the 107 ground-truth rallies recovered from a BetterPlay AI cut.  The
trajectory is cached rather than re-decoded, so this needs no video and runs in well under a
second.

Regenerate the fixture with:
    .venv/bin/python scripts/rally_cache.py --video IMG_4833.MOV --calibration-preset IMG_4833
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from rally_eval import metrics
from ttcut_worker.calibration import TableCalibration
from ttcut_worker.rallies import group_rallies
from ttcut_worker.rally_params import DEFAULT_RALLY_PARAMS
from ttcut_worker.table_geometry import resolve_net_geometry
from ttcut_worker.types import TrajectoryPoint

FIXTURES = Path(__file__).parent / "fixtures" / "rally"

# scripts/rally_fit.py, 2026-09-05: 5-fold held-out frame IoU mean 0.8183 (min 0.8064).
# The floor is the fold mean less a small margin, so ordinary drift fails here before it
# reaches a user. The pre-rewrite pipeline scored 0.5238 on this same metric.
RALLY_IOU_FLOOR = 0.79
TIOU_RECALL_FLOOR = 0.90
GROUND_TRUTH_RALLIES = 107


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
        params=DEFAULT_RALLY_PARAMS, duration_seconds=meta["duration_seconds"],
    )
    truth = json.loads((FIXTURES / "IMG_4833.gt.json").read_text())
    return (
        [(r.start_time, r.end_time) for r in rallies],
        [(r["rally_start_seconds"], r["rally_end_seconds"]) for r in truth["rallies"]],
        float(truth["source_duration_seconds"]),
        rallies,
    )


def test_frame_iou_stays_above_the_committed_floor(prediction):
    predicted, truth, duration, _ = prediction
    scores = metrics.frame_scores(predicted, truth, duration)
    assert scores["iou"] >= RALLY_IOU_FLOOR, f"frame IoU regressed to {scores['iou']:.4f}"


def test_most_rallies_are_matched_at_half_overlap(prediction):
    predicted, truth, _, _ = prediction
    matched = metrics.match(predicted, truth)
    hits = sum(1 for _, _, value in matched if value >= 0.5)
    assert hits / len(truth) >= TIOU_RECALL_FLOOR, f"only {hits}/{len(truth)} matched at tIoU 0.5"


def test_rally_count_is_close_to_the_truth(prediction):
    predicted, truth, _, _ = prediction
    assert abs(len(predicted) - len(truth)) <= 15
    assert len(truth) == GROUND_TRUTH_RALLIES


def test_almost_no_rally_is_missed_entirely(prediction):
    # Over-suppression is the failure mode this segmenter is most prone to: the two rallies
    # it does miss are ones where the ball detector barely fires at all (8% and 34% of frames
    # visible), not ones the segmenter threw away.
    predicted, truth, _, _ = prediction
    assert metrics.structure(predicted, truth)["misses"] <= 2


def test_merging_and_false_positives_stay_rare(prediction):
    predicted, truth, _, _ = prediction
    structure = metrics.structure(predicted, truth)
    assert structure["merges"] <= 4          # the bounce-gap grouper produced 22
    assert structure["false_positives"] <= 10   # and 35


def test_boundaries_are_tight(prediction):
    predicted, truth, _, _ = prediction
    matched = metrics.match(predicted, truth)
    errors = metrics.boundary_errors(predicted, truth, matched)
    assert errors["start"]["sd"] <= 0.6      # was 1.72 before the rewrite
    assert abs(errors["start"]["median"]) <= 0.5


def test_every_rally_reports_a_positive_bounce_count(prediction):
    *_, rallies = prediction
    # rallySchema declares bounce_count positive and segments.ts filters highlights on it.
    assert all(rally.bounce_count >= 1 for rally in rallies)
    assert all(rally.end_time > rally.start_time for rally in rallies)
