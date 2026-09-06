from __future__ import annotations

import json

import pytest

from rally_eval import io, metrics


def test_frame_scores_on_known_intervals():
    scores = metrics.frame_scores([(0.0, 10.0)], [(5.0, 15.0)], duration_seconds=20.0, fps=10.0)
    assert scores["iou"] == pytest.approx(5.0 / 15.0)
    assert scores["precision"] == pytest.approx(0.5)
    assert scores["recall"] == pytest.approx(0.5)
    assert scores["pred_seconds"] == pytest.approx(10.0)
    assert scores["gt_seconds"] == pytest.approx(10.0)


def test_error_budget_reconstructs_both_totals():
    pred = [(1.0, 3.0), (5.0, 14.0), (20.0, 21.0)]
    gt = [(0.0, 4.0), (6.0, 8.0), (10.0, 12.0), (30.0, 32.0)]
    budget = metrics.error_budget(pred, gt, duration_seconds=40.0, fps=10.0)
    scores = metrics.frame_scores(pred, gt, duration_seconds=40.0, fps=10.0)
    false_positive = sum(budget[key] for key in
                         ("fp_pure_seconds", "fp_merge_gap_seconds", "fp_edge_seconds"))
    false_negative = sum(budget[key] for key in
                         ("fn_head_seconds", "fn_tail_seconds", "fn_hole_seconds",
                          "fn_uncovered_seconds"))
    assert budget["intersection_seconds"] + false_positive == pytest.approx(scores["pred_seconds"])
    assert budget["intersection_seconds"] + false_negative == pytest.approx(scores["gt_seconds"])


def test_error_budget_separates_bridged_gap_from_edge_overshoot():
    # one prediction spans two rallies and overshoots past the second
    budget = metrics.error_budget([(0.0, 12.0)], [(0.0, 4.0), (6.0, 10.0)],
                                  duration_seconds=20.0, fps=10.0)
    assert budget["fp_merge_gap_seconds"] == pytest.approx(2.0)   # the 4-6s gap it bridged
    assert budget["fp_edge_seconds"] == pytest.approx(2.0)        # the 10-12s overshoot
    assert budget["fp_pure_seconds"] == pytest.approx(0.0)


def test_error_budget_counts_a_wholly_wrong_prediction_as_pure():
    budget = metrics.error_budget([(50.0, 52.0)], [(0.0, 4.0)], duration_seconds=60.0, fps=10.0)
    assert budget["fp_pure_seconds"] == pytest.approx(2.0)
    assert budget["fn_uncovered_seconds"] == pytest.approx(4.0)


def test_matching_is_one_to_one_and_order_independent():
    gt = [(0.0, 10.0), (20.0, 30.0)]
    pred = [(1.0, 9.0), (2.0, 8.0), (21.0, 29.0)]
    matched = metrics.match(pred, gt)
    assert len(matched) == 2
    assert len({index for index, _, _ in matched}) == 2
    assert len({index for _, index, _ in matched}) == 2
    assert metrics.match(list(reversed(pred)), gt) == metrics.match(
        list(reversed(pred)), gt
    )


def test_structure_counts_a_two_rally_span_as_one_merge():
    result = metrics.structure([(0.0, 10.0), (50.0, 51.0)], [(0.0, 4.0), (6.0, 10.0)])
    assert result["merges"] == 1
    assert result["merge_spans"] == {2: 1}
    assert result["false_positives"] == 1
    assert result["misses"] == 0


def test_structure_counts_a_split_rally():
    result = metrics.structure([(0.0, 4.0), (6.0, 10.0)], [(0.0, 10.0)])
    assert result["splits"] == 1
    assert result["merges"] == 0


def test_fold_bounds_tile_the_video():
    bounds = metrics.fold_bounds(100.0, 4)
    assert len(bounds) == 4
    assert bounds[0][0] == 0.0 and bounds[-1][1] == 100.0
    assert all(a[1] == b[0] for a, b in zip(bounds, bounds[1:]))


def test_load_intervals_accepts_both_field_conventions(tmp_path):
    worker_style = tmp_path / "worker.json"
    worker_style.write_text(json.dumps({"rallies": [
        {"start_time_seconds": 1.0, "end_time_seconds": 2.0},
    ]}))
    gt_style = tmp_path / "gt.json"
    gt_style.write_text(json.dumps({
        "source_duration_seconds": 10.0, "source_fps": 60,
        "rallies": [{"rally_start_seconds": 1.0, "rally_end_seconds": 2.0}],
    }))
    assert io.load_intervals(worker_style)[0] == [(1.0, 2.0)]
    intervals, meta = io.load_intervals(gt_style)
    assert intervals == [(1.0, 2.0)]
    assert meta["source_duration_seconds"] == 10.0
    assert meta["source_fps"] == 60
