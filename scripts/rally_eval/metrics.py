"""Frame- and segment-level scoring for rally intervals. Pure numpy, no I/O.

Every interval is a ``(start_seconds, end_seconds)`` pair, half-open, and every mask is a
boolean array over frames at a fixed rate, so ``mask[i]`` covers ``[i / fps, (i + 1) / fps)``.
"""
from __future__ import annotations

from typing import Iterable, Sequence

import numpy as np

Intervals = Sequence[tuple[float, float]]

DEFAULT_FPS = 60.0


def to_mask(intervals: Intervals, duration_seconds: float, fps: float = DEFAULT_FPS) -> np.ndarray:
    frames = int(round(duration_seconds * fps))
    mask = np.zeros(frames, dtype=bool)
    for start, end in intervals:
        low = max(0, int(round(start * fps)))
        high = min(frames, int(round(end * fps)))
        if high > low:
            mask[low:high] = True
    return mask


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Maximal ``[start, end)`` runs of True."""
    if not mask.any():
        return []
    padded = np.concatenate([[False], mask, [False]])
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return list(zip(edges[0::2].tolist(), edges[1::2].tolist()))


def frame_scores(pred: Intervals, gt: Intervals, duration_seconds: float,
                 fps: float = DEFAULT_FPS) -> dict:
    predicted = to_mask(pred, duration_seconds, fps)
    truth = to_mask(gt, duration_seconds, fps)
    intersection = int((predicted & truth).sum())
    union = int((predicted | truth).sum())
    return {
        "iou": intersection / union if union else 0.0,
        "precision": intersection / int(predicted.sum()) if predicted.any() else 0.0,
        "recall": intersection / int(truth.sum()) if truth.any() else 0.0,
        "pred_seconds": int(predicted.sum()) / fps,
        "gt_seconds": int(truth.sum()) / fps,
        "intersection_seconds": intersection / fps,
    }


def error_budget(pred: Intervals, gt: Intervals, duration_seconds: float,
                 fps: float = DEFAULT_FPS) -> dict:
    """Decompose the error into terms that each point at a different fix.

    False-positive seconds split by *why* a predicted frame is wrong:
    ``pure`` (the whole prediction hits no rally), ``merge_gap`` (the prediction bridges the
    gap between two rallies it both overlaps) and ``edge`` (overshoot past a rally it does hit).
    False-negative seconds split by *where* a missed frame sits inside its rally: ``head``,
    ``tail``, ``hole`` (an interior dropout) and ``uncovered`` (nothing overlapped at all).

    ``intersection`` plus the three FP terms reconstructs the predicted seconds exactly, and
    plus the four FN terms reconstructs the ground-truth seconds.
    """
    truth = to_mask(gt, duration_seconds, fps)
    predicted = to_mask(pred, duration_seconds, fps)
    frames = len(truth)
    budget = {
        "intersection": int((predicted & truth).sum()),
        "fp_pure": 0, "fp_merge_gap": 0, "fp_edge": 0,
        "fn_head": 0, "fn_tail": 0, "fn_hole": 0, "fn_uncovered": 0,
    }

    def bounds(interval: tuple[float, float]) -> tuple[int, int]:
        return (max(0, int(round(interval[0] * fps))), min(frames, int(round(interval[1] * fps))))

    truth_bounds = [bounds(interval) for interval in gt]

    for interval in pred:
        low, high = bounds(interval)
        if high <= low:
            continue
        overlapping = [(a, b) for a, b in truth_bounds if b > low and a < high]
        window = np.zeros(frames, dtype=bool)
        window[low:high] = True
        wrong = window & ~truth
        if not overlapping:
            budget["fp_pure"] += int(wrong.sum())
            continue
        # frames between the first and last rally this prediction touches are bridged gap;
        # anything outside that span is overshoot past an edge
        span_start, span_end = overlapping[0][0], overlapping[-1][1]
        for start, end in _runs(wrong):
            if start >= span_start and end <= span_end:
                budget["fp_merge_gap"] += end - start
            else:
                budget["fp_edge"] += end - start

    for start, end in truth_bounds:
        if end <= start:
            continue
        covered = np.flatnonzero(predicted[start:end])
        missing = _runs(~predicted[start:end])
        if covered.size == 0:
            budget["fn_uncovered"] += end - start
            continue
        first, last = int(covered[0]), int(covered[-1])
        for low, high in missing:
            if high <= first:
                budget["fn_head"] += high - low
            elif low > last:
                budget["fn_tail"] += high - low
            else:
                budget["fn_hole"] += high - low

    return {f"{name}_seconds": value / fps for name, value in budget.items()}


def temporal_iou(a: tuple[float, float], b: tuple[float, float]) -> float:
    intersection = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return intersection / union if union > 0 else 0.0


def match(pred: Intervals, gt: Intervals) -> list[tuple[int, int, float]]:
    """Greedy one-to-one matching, best temporal IoU first.

    Ties break on ``(gt_index, pred_index)`` so the result never depends on input order.
    Returns ``(gt_index, pred_index, tiou)`` for every pair with a non-zero overlap.
    """
    scored = [
        (temporal_iou(g, p), i, j)
        for i, g in enumerate(gt) for j, p in enumerate(pred)
        if temporal_iou(g, p) > 0
    ]
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    taken_gt: set[int] = set()
    taken_pred: set[int] = set()
    matched: list[tuple[int, int, float]] = []
    for value, i, j in scored:
        if i in taken_gt or j in taken_pred:
            continue
        taken_gt.add(i)
        taken_pred.add(j)
        matched.append((i, j, value))
    return sorted(matched)


def match_scores(matched: Sequence[tuple[int, int, float]], pred_count: int, gt_count: int,
                 thresholds: Iterable[float] = (0.3, 0.5, 0.7)) -> dict:
    scores = {}
    for threshold in thresholds:
        hits = sum(1 for _, _, value in matched if value >= threshold)
        precision = hits / pred_count if pred_count else 0.0
        recall = hits / gt_count if gt_count else 0.0
        scores[f"{threshold:.2f}"] = {
            "matched": hits, "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        }
    return scores


def boundary_errors(pred: Intervals, gt: Intervals, matched: Sequence[tuple[int, int, float]],
                    threshold: float = 0.5) -> dict:
    """Signed start/end error on confidently matched pairs, in seconds.

    The standard deviation is the number that matters: a constant offset is removable by
    fitting a padding constant, spread is not.
    """
    pairs = [(i, j) for i, j, value in matched if value >= threshold]
    if not pairs:
        return {"count": 0}
    start = np.array([pred[j][0] - gt[i][0] for i, j in pairs])
    end = np.array([pred[j][1] - gt[i][1] for i, j in pairs])
    summary = {"count": len(pairs)}
    for name, values in (("start", start), ("end", end)):
        summary[name] = {
            "mean": float(values.mean()), "median": float(np.median(values)),
            "p10": float(np.percentile(values, 10)), "p90": float(np.percentile(values, 90)),
            "mae": float(np.abs(values).mean()), "sd": float(values.std()),
        }
    return summary


def structure(pred: Intervals, gt: Intervals, minimum_overlap: float = 0.2) -> dict:
    """Merge / split / false-positive / miss counts, the shape of the failure."""
    def overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
        return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))

    per_pred = [sum(1 for g in gt if overlap(g, p) > minimum_overlap) for p in pred]
    per_gt = [sum(1 for p in pred if overlap(g, p) > minimum_overlap) for g in gt]
    false_positive_durations = [pred[j][1] - pred[j][0] for j, n in enumerate(per_pred) if n == 0]
    spans: dict[int, int] = {}
    for count in per_pred:
        if count >= 2:
            spans[count] = spans.get(count, 0) + 1
    return {
        "merges": sum(1 for n in per_pred if n >= 2),
        "merge_spans": dict(sorted(spans.items())),
        "splits": sum(1 for n in per_gt if n >= 2),
        "false_positives": len(false_positive_durations),
        "false_positives_under_2s": sum(1 for d in false_positive_durations if d < 2.0),
        "false_positive_seconds": float(sum(false_positive_durations)),
        "misses": sum(1 for n in per_gt if n == 0),
    }


def fold_bounds(duration_seconds: float, folds: int) -> list[tuple[float, float]]:
    """Contiguous time blocks.

    Contiguous rather than shuffled because only contiguous blocks keep genuine idle->play
    transitions in the held-out data, and because the feature windows are centred, so a
    shuffled split would leak across every boundary.
    """
    edges = np.linspace(0.0, duration_seconds, folds + 1)
    return [(float(edges[i]), float(edges[i + 1])) for i in range(folds)]


def clip_to_window(intervals: Intervals, window: tuple[float, float],
                   guard_seconds: float = 0.0) -> list[tuple[float, float]]:
    """Intervals cropped to a fold, with a guard band excluded at each end."""
    low, high = window[0] + guard_seconds, window[1] - guard_seconds
    cropped = []
    for start, end in intervals:
        a, b = max(start, low), min(end, high)
        if b > a:
            cropped.append((a, b))
    return cropped
