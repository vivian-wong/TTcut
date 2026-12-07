#!/usr/bin/env python3
"""Fit the rally segmenter's constants against ground truth, with cross-validation.

    .venv/bin/python scripts/rally_fit.py \
        --cache artifacts/rally-cache/IMG_4833-<key>.meta.json \
        --gt IMG_4833_rallies_betterplay.json

Add ``--pose worker/tests/fixtures/rally/IMG_4833.pose.npz --recall-bias 1.0`` to fit the
pose-augmented parameters (see scripts/pose_signals.py).

Folds are contiguous blocks of the video, not shuffled rallies: only contiguous blocks keep
genuine idle->play transitions in the held-out data, and the features use centred windows, so
a shuffled split would leak across every boundary.  A guard band at each fold edge is excluded
from both fitting and scoring.

Dev-only.  Nothing here is imported by the worker, so scikit-learn stays out of the shipped
runtime -- the logistic regression is ~30 lines of Newton iteration below.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "worker"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rally_cache import load_points  # noqa: E402
from rally_eval import io, metrics  # noqa: E402
from ttcut_worker.calibration import TableCalibration  # noqa: E402
from ttcut_worker.pose import PoseSignals  # noqa: E402
from ttcut_worker.rally_features import FEATURE_NAMES, rally_features  # noqa: E402
from ttcut_worker.rally_params import MAX_MIN_GAP_SECONDS, RallyParams  # noqa: E402
from ttcut_worker.rally_segmenter import _runs, logits, pad, repair, viterbi  # noqa: E402
from ttcut_worker.table_geometry import resolve_net_geometry  # noqa: E402

SEED_LEAD_IN = 1.5
SEED_LEAD_OUT = 1.0
PENALTY_GRID = (0.0, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0)
# Rounded because np.arange accumulates float error, and min_gap has a hard cap that a
# 1e-16 overshoot would trip.
MIN_PLAY_GRID = np.round(np.arange(0.0, 3.01, 0.25), 2)
MIN_GAP_GRID = np.round(np.arange(0.10, MAX_MIN_GAP_SECONDS + 1e-9, 0.05), 2)
LEAD_GRID = np.round(np.arange(0.0, 3.001, 0.05), 2)
L2_GRID = (0.01, 0.1, 1.0)


def fit_logistic(design: np.ndarray, target: np.ndarray, l2: float,
                 iterations: int = 25) -> np.ndarray:
    """L2-regularised logistic regression by Newton iteration. Intercept is not penalised."""
    rows, columns = design.shape
    augmented = np.hstack([design, np.ones((rows, 1))])
    weights = np.zeros(columns + 1)
    penalty = np.eye(columns + 1) * l2
    penalty[-1, -1] = 0.0
    for _ in range(iterations):
        odds = augmented @ weights
        probability = 1.0 / (1.0 + np.exp(-np.clip(odds, -30, 30)))
        variance = np.clip(probability * (1.0 - probability), 1e-6, None)
        gradient = augmented.T @ (target - probability) - penalty @ weights
        hessian = (augmented.T * variance) @ augmented + penalty
        try:
            step = np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError:
            break
        weights += step
        if np.max(np.abs(step)) < 1e-7:
            break
    return weights


def mask_from_intervals(times: np.ndarray, intervals) -> np.ndarray:
    """Times are sorted, so slice-assign per interval instead of OR-ing whole arrays."""
    mask = np.zeros(len(times), dtype=bool)
    if not intervals:
        return mask
    starts = np.searchsorted(times, [a for a, _ in intervals], side="left")
    ends = np.searchsorted(times, [b for _, b in intervals], side="left")
    for low, high in zip(starts, ends):
        mask[low:high] = True
    return mask


def erode(intervals, lead_in: float, lead_out: float):
    """Shrink the padded ground truth back to the play it was padded around.

    Fitting the classifier on padded labels teaches it to fire during the pad, which then
    makes the padding parameters unidentifiable -- the emissions would already absorb them.
    """
    eroded = []
    for start, end in intervals:
        a, b = start + lead_in, end - lead_out
        if b - a < 0.5:                       # never erode a rally out of existence
            middle = (start + end) / 2
            a, b = middle - 0.25, middle + 0.25
        eroded.append((a, b))
    return eroded


# Training IoU is nearly flat across a wide band of settings -- configurations a couple of
# percent apart on IoU differ threefold in how many short rallies they delete -- so taking the
# argmax fits noise and generalises worse. Anything within this tolerance of the best is
# treated as tied, and the tie goes to whichever keeps more of the ground truth.
IOU_TIE_TOLERANCE = 0.005


def score(prediction: np.ndarray, truth: np.ndarray, region: np.ndarray) -> tuple[float, float]:
    """(IoU, recall) on the given region. Recall is the tie-break."""
    predicted = prediction & region
    actual = truth & region
    union = int((predicted | actual).sum())
    hit = int((predicted & actual).sum())
    total = int(actual.sum())
    return (float(hit) / union if union else 0.0, float(hit) / total if total else 0.0)


def iou(prediction: np.ndarray, truth: np.ndarray, region: np.ndarray) -> float:
    return score(prediction, truth, region)[0]


def pick(candidates: list) -> tuple:
    """Best IoU, then most recall among everything within the tolerance of it.

    Selection is against the *global* best, not pairwise against a running incumbent: a
    pairwise tolerance comparison is not transitive, and a chain of individually-tolerable
    drops walks the search all the way to the edge of the grid.
    """
    best_iou = max(entry[0][0] for entry in candidates)
    tied = [entry for entry in candidates if entry[0][0] >= best_iou - IOU_TIE_TOLERANCE]
    return max(tied, key=lambda entry: entry[0][1])


def decode(logit: np.ndarray, params: RallyParams, times: np.ndarray, fps: float,
           duration: float) -> np.ndarray:
    states = repair(viterbi(logit, params.enter_penalty, params.exit_penalty), fps,
                    params.min_play_seconds, params.min_gap_seconds)
    sample = 1.0 / fps
    intervals = [(float(times[a]), float(times[b - 1]) + sample) for a, b in _runs(states)]
    return mask_from_intervals(
        times, pad(intervals, params.lead_in_seconds, params.lead_out_seconds, duration))


def fit_fold(matrix: np.ndarray, times: np.ndarray, gt_intervals, train: np.ndarray,
             fps: float, duration: float, quiet: bool, rounds: int = 2,
             feature_names: tuple[str, ...] = FEATURE_NAMES) -> RallyParams:
    truth = mask_from_intervals(times, gt_intervals)
    lead_in, lead_out = SEED_LEAD_IN, SEED_LEAD_OUT
    params = None
    for round_index in range(rounds):
        labels = mask_from_intervals(times, erode(gt_intervals, lead_in, lead_out))
        mean = matrix[train].mean(axis=0)
        scale = matrix[train].std(axis=0)
        scale[scale < 1e-6] = 1.0
        standardised = (matrix - mean) / scale

        # pick L2 on an inner split of the training frames only
        inner = np.flatnonzero(train)
        cut = len(inner) // 2
        best_l2, best_inner = L2_GRID[0], -1.0
        for l2 in L2_GRID:
            coefficients = fit_logistic(standardised[inner[:cut]], labels[inner[:cut]].astype(float), l2)
            odds = standardised[inner[cut:]] @ coefficients[:-1] + coefficients[-1]
            accuracy = float(((odds > 0) == labels[inner[cut:]]).mean())
            if accuracy > best_inner:
                best_l2, best_inner = l2, accuracy
        coefficients = fit_logistic(standardised[train], labels[train].astype(float), best_l2)

        params = RallyParams(
            feature_mean=tuple(mean), feature_scale=tuple(scale),
            weights=tuple(coefficients[:-1]), intercept=float(coefficients[-1]),
            enter_penalty=4.0, exit_penalty=4.0,
            min_play_seconds=1.5, min_gap_seconds=MAX_MIN_GAP_SECONDS,
            lead_in_seconds=lead_in, lead_out_seconds=lead_out,
            feature_names=feature_names,
        )
        logit = logits_from(standardised, params)

        # Joint over the decode and repair constants. Searching them one after another
        # lands in a coordinate-descent trap: with min_play fixed at a large value the
        # penalties look useless, and with no penalties min_play is the only smoother left,
        # so the pair (exit_penalty high, min_play small) is never reached -- even though it
        # scores the same and keeps roughly three times as many short rallies.
        candidates = []
        for enter in PENALTY_GRID:
            for leave in PENALTY_GRID:
                decoded = viterbi(logit, enter, leave)
                for min_play in MIN_PLAY_GRID:
                    for min_gap in MIN_GAP_GRID:
                        repaired = repair(decoded, fps, float(min_play), float(min_gap))
                        intervals = [(float(times[a]), float(times[b - 1]) + 1.0 / fps)
                                     for a, b in _runs(repaired)]
                        predicted = mask_from_intervals(times, pad(
                            intervals, params.lead_in_seconds, params.lead_out_seconds, duration))
                        candidates.append((
                            score(predicted, truth, train),
                            replace(params, enter_penalty=enter, exit_penalty=leave,
                                    min_play_seconds=float(min_play),
                                    min_gap_seconds=float(min_gap)),
                            repaired))
        best = pick(candidates)
        params, states_repaired = best[1], best[2]

        raw_intervals = [(float(times[a]), float(times[b - 1]) + 1.0 / fps)
                         for a, b in _runs(states_repaired)]
        candidates = []
        for candidate_in in LEAD_GRID:
            for candidate_out in LEAD_GRID:
                predicted = mask_from_intervals(times, pad(
                    raw_intervals, float(candidate_in), float(candidate_out), duration))
                candidates.append((
                    score(predicted, truth, train),
                    replace(params, lead_in_seconds=float(candidate_in),
                            lead_out_seconds=float(candidate_out))))
        best = pick(candidates)
        params = best[1]
        lead_in, lead_out = params.lead_in_seconds, params.lead_out_seconds
        if not quiet:
            print(f"    round {round_index + 1}: train IoU {best[0][0]:.4f} R {best[0][1]:.4f}  "
                  f"enter {params.enter_penalty:g} exit {params.exit_penalty:g} "
                  f"min_play {params.min_play_seconds:.2f} min_gap {params.min_gap_seconds:.2f} "
                  f"lead {lead_in:.2f}/{lead_out:.2f} l2 {best_l2}")
    return params


def logits_from(standardised: np.ndarray, params: RallyParams) -> np.ndarray:
    return standardised @ np.asarray(params.weights) + params.intercept


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True, help="the .meta.json from rally_cache")
    parser.add_argument("--gt", type=Path, required=True)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--guard-seconds", type=float, default=5.0)
    parser.add_argument("--rounds", type=int, default=1,
                        help="label-erosion refit rounds; a second round measurably hurt held-out")
    parser.add_argument("--pose", type=Path, help="pose signals .npz from pose_signals.py")
    parser.add_argument("--recall-bias", type=float, default=0.0,
                        help="added to the fitted intercept; trades junk clips for recall")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    meta = json.loads(args.cache.read_text())
    trajectory = args.cache.with_name(args.cache.name.replace(".meta.json", ".trajectory.npz"))
    points = load_points(trajectory)
    calibration_meta = meta["calibration"]
    calibration = TableCalibration.from_points(
        calibration_meta["video_width"], calibration_meta["video_height"],
        calibration_meta["points"])
    geometry = resolve_net_geometry(calibration, meta.get("table_analysis"))
    pose = PoseSignals.load(args.pose) if args.pose else None
    features = rally_features(points, meta["bounce_frames"], calibration, geometry, pose)
    times, matrix, fps = features.time, features.matrix, features.analysis_fps
    names = features.names
    bias = args.recall_bias

    gt_intervals, gt_meta = io.load_intervals(args.gt)
    duration = float(gt_meta.get("source_duration_seconds") or times[-1])
    truth = mask_from_intervals(times, gt_intervals)
    print(f"{len(points)} analysed frames at {fps:.3f} fps, {len(gt_intervals)} ground-truth "
          f"rallies, net axis {geometry.axis} ({geometry.source})")
    print(f"in-play frames: {truth.mean() * 100:.1f}%\n")

    edges = np.linspace(0.0, duration, args.folds + 1)
    per_fold = []
    held_out_prediction = np.zeros(len(times), dtype=bool)
    for index in range(args.folds):
        low, high = edges[index], edges[index + 1]
        held_out = (times >= low + args.guard_seconds) & (times < high - args.guard_seconds)
        train = ~((times >= low - args.guard_seconds) & (times < high + args.guard_seconds))
        print(f"  fold {index + 1}  hold out {low:.0f}-{high:.0f}s "
              f"({held_out.sum()} frames, train {train.sum()})")
        params = fit_fold(matrix, times, gt_intervals, train, fps, duration, quiet=False,
                          rounds=args.rounds, feature_names=names)
        standardised = (matrix - np.asarray(params.feature_mean)) / np.asarray(params.feature_scale)
        predicted = decode(logits_from(standardised, params) + bias, params, times, fps, duration)
        in_fold = (times >= low) & (times < high)
        held_out_prediction[in_fold] = predicted[in_fold]
        score = iou(predicted, truth, held_out)
        per_fold.append(score)
        print(f"    held-out IoU {score:.4f}\n")

    spread = max(per_fold) - min(per_fold)
    print(f"folds  mean {np.mean(per_fold):.4f}  min {min(per_fold):.4f}  "
          f"max {max(per_fold):.4f}  spread {spread:.4f}")
    # Every rally scored by a model that never saw it: the honest count of what gets missed.
    stitched = [(float(times[a]), float(times[b - 1]) + 1.0 / fps)
                for a, b in _runs(held_out_prediction)]
    shape = metrics.structure(stitched, gt_intervals)
    print(f"held-out rallies: {len(stitched)} clips, {shape['misses']} of "
          f"{len(gt_intervals)} missed, {shape['false_positives']} junk, "
          f"{shape['splits']} split, {shape['merges']} merged")

    print("\nrefitting on the whole video for the committed defaults ...")
    everything = np.ones(len(times), dtype=bool)
    final = fit_fold(matrix, times, gt_intervals, everything, fps, duration, quiet=False,
                     rounds=args.rounds, feature_names=names)
    final = replace(final, intercept=final.intercept + bias)
    standardised = (matrix - np.asarray(final.feature_mean)) / np.asarray(final.feature_scale)
    whole = iou(decode(logits_from(standardised, final), final, times, fps, duration),
                truth, everything)
    print(f"whole-video IoU {whole:.4f} (optimistic; the fold mean is the honest number)\n")
    print("DEFAULT_RALLY_PARAMS = RallyParams(")
    print(f"    feature_mean={tuple(float(round(v, 6)) for v in final.feature_mean)},")
    print(f"    feature_scale={tuple(float(round(v, 6)) for v in final.feature_scale)},")
    print(f"    weights={tuple(float(round(v, 6)) for v in final.weights)},")
    print(f"    intercept={final.intercept:.6f},")
    print(f"    enter_penalty={final.enter_penalty:g},")
    print(f"    exit_penalty={final.exit_penalty:g},")
    print(f"    min_play_seconds={final.min_play_seconds:.2f},")
    print(f"    min_gap_seconds={final.min_gap_seconds:.2f},")
    print(f"    lead_in_seconds={final.lead_in_seconds:.2f},")
    print(f"    lead_out_seconds={final.lead_out_seconds:.2f},")
    if names != FEATURE_NAMES:
        print("    feature_names=POSE_AUGMENTED_FEATURE_NAMES,")
    print(")")
    print("\nfeature weights:")
    for name, weight in sorted(zip(names, final.weights), key=lambda p: -abs(p[1])):
        print(f"  {name:<18} {weight:+.3f}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({
            "gt": str(args.gt), "cache": str(args.cache),
            "fold_iou": per_fold, "fold_mean": float(np.mean(per_fold)), "spread": spread,
            "held_out_structure": shape, "recall_bias": bias,
            "whole_video_iou": whole,
            "params": {k: list(v) if isinstance(v, tuple) else v
                       for k, v in final.__dict__.items()},
        }, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
