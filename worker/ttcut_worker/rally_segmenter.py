"""Turn per-frame rally features into rally intervals.

A logistic score per frame, decoded by Viterbi over a two-state (idle / play) chain, then
repaired for duration and padded.

With two states and log-odds emissions the Viterbi objective collapses to

    maximise  sum_t  state_t * logit_t  -  enter * (idle->play)  -  exit * (play->idle)

so the whole transition model is two scalars.  That is hysteresis, derived rather than
guessed, and decoded globally instead of by a greedy left-to-right scan -- which matters
because a greedy scan cannot undo an early mistake, and a rally that dips below threshold in
the middle is exactly the case that must not be split.
"""
from __future__ import annotations

import numpy as np

from .rally_features import RallyFeatures
from .rally_params import MIN_OUTPUT_GAP_SECONDS, RallyParams

Interval = tuple[float, float]


def logits(features: RallyFeatures, params: RallyParams) -> np.ndarray:
    scale = np.asarray(params.feature_scale, dtype=np.float64)
    standardised = (features.columns(params.feature_names)
                    - np.asarray(params.feature_mean)) / np.where(
        scale > 0, scale, 1.0)
    return standardised @ np.asarray(params.weights, dtype=np.float64) + params.intercept


def viterbi(logit: np.ndarray, enter_penalty: float, exit_penalty: float) -> np.ndarray:
    """Best play/idle assignment. Returns a boolean array, True where the ball is in play."""
    count = len(logit)
    if count == 0:
        return np.zeros(0, dtype=bool)
    best_idle, best_play = 0.0, logit[0]
    from_idle = np.zeros(count, dtype=bool)   # did state IDLE at t come from PLAY at t-1?
    from_play = np.zeros(count, dtype=bool)   # did state PLAY at t come from IDLE at t-1?
    for index in range(1, count):
        stay_idle = best_idle
        leave_play = best_play - exit_penalty
        next_idle = max(stay_idle, leave_play)
        from_idle[index] = leave_play > stay_idle

        stay_play = best_play
        leave_idle = best_idle - enter_penalty
        next_play = max(stay_play, leave_idle) + logit[index]
        from_play[index] = leave_idle > stay_play

        best_idle, best_play = next_idle, next_play

    states = np.zeros(count, dtype=bool)
    playing = best_play >= best_idle
    for index in range(count - 1, 0, -1):
        states[index] = playing
        playing = (not from_play[index]) if playing else from_idle[index]
    states[0] = playing
    return states


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    if not mask.any():
        return []
    padded = np.concatenate([[False], mask, [False]])
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return list(zip(edges[0::2].tolist(), edges[1::2].tolist()))


def repair(states: np.ndarray, analysis_fps: float, min_play_seconds: float,
           min_gap_seconds: float) -> np.ndarray:
    """Close short dropouts, then discard short bursts.

    The order matters: filling first lets a rally that stuttered be judged on its full
    length, whereas dropping first would delete the pieces before they could be rejoined.
    """
    repaired = states.copy()
    minimum_gap = int(round(min_gap_seconds * analysis_fps))
    if minimum_gap > 0:
        for start, end in _runs(~repaired):
            if end - start < minimum_gap and start > 0 and end < len(repaired):
                repaired[start:end] = True
    minimum_play = int(round(min_play_seconds * analysis_fps))
    if minimum_play > 0:
        for start, end in _runs(repaired):
            if end - start < minimum_play:
                repaired[start:end] = False
    return repaired


def pad(intervals: list[Interval], lead_in: float, lead_out: float,
        duration_seconds: float | None) -> list[Interval]:
    """Grow each rally to the ground truth's convention, without letting two of them touch.

    Where padding would overlap, the boundary goes to the midpoint of the *unpadded* gap and
    keeps MIN_OUTPUT_GAP_SECONDS clear, matching the split rule used for custom clips.
    """
    if not intervals:
        return []
    limit = duration_seconds if duration_seconds and duration_seconds > 0 else None
    padded = [[start - lead_in, end + lead_out, start, end] for start, end in intervals]
    for earlier, later in zip(padded, padded[1:]):
        if later[0] < earlier[1]:
            midpoint = (earlier[3] + later[2]) / 2
            earlier[1] = min(earlier[1], midpoint - MIN_OUTPUT_GAP_SECONDS / 2)
            later[0] = max(later[0], midpoint + MIN_OUTPUT_GAP_SECONDS / 2)
    result: list[Interval] = []
    for start, end, raw_start, raw_end in padded:
        start = max(0.0, start)
        if limit is not None:
            end = min(end, limit)
        if end <= start:                      # padding collapsed it; keep the detected span
            start, end = raw_start, raw_end
        result.append((start, end))
    return result


def segment(features: RallyFeatures, params: RallyParams,
            duration_seconds: float | None = None) -> list[Interval]:
    if features.matrix.shape[0] == 0:
        return []
    odds = logits(features, params)
    states = viterbi(odds, params.enter_penalty, params.exit_penalty)
    states = repair(states, features.analysis_fps,
                    params.min_play_seconds, params.min_gap_seconds)
    sample_seconds = 1.0 / features.analysis_fps
    intervals = [
        (float(features.time[start]), float(features.time[end - 1]) + sample_seconds)
        for start, end in _runs(states)
    ]
    if params.recovery_exit_penalty is not None:
        recovery = repair(viterbi(odds, params.enter_penalty, params.recovery_exit_penalty),
                          features.analysis_fps, params.recovery_min_play_seconds,
                          params.min_gap_seconds)
        additions = []
        for start, end in _runs(recovery):
            candidate = (float(features.time[start]),
                         float(features.time[end - 1]) + sample_seconds)
            # The sensitive pass may split long play during a brief ball dropout.
            # Only add disjoint discoveries; keep the main pass's complete rallies.
            if not any(min(candidate[1], b) > max(candidate[0], a) for a, b in intervals):
                additions.append(candidate)
        intervals = sorted(intervals + additions)
    padded = pad(intervals, params.lead_in_seconds, params.lead_out_seconds, duration_seconds)
    if params.clip_filter is None:
        return padded
    model = params.clip_filter
    matrix = clip_features(features, intervals, params.feature_names)
    scores = ((matrix - np.asarray(model.feature_mean)) / np.asarray(model.feature_scale)
              @ np.asarray(model.weights) + model.intercept)
    # Preserve the candidate boundaries, including gaps allocated before rejection.
    return [clip for clip, score in zip(padded, scores) if score >= model.threshold]


def clip_features(features: RallyFeatures, intervals: list[Interval],
                  names: tuple[str, ...]) -> np.ndarray:
    """Summarise only detected play; editorial padding must not dilute the evidence."""
    matrix = features.columns(names)
    rows = []
    for start, end in intervals:
        low, high = np.searchsorted(features.time, (start, end), side="left")
        if high <= low:
            raise ValueError("clip has no analysed frames")
        rows.append([np.log1p(end - start), *matrix[low:high].mean(axis=0)])
    return np.asarray(rows, dtype=np.float64).reshape(-1, len(names) + 1)
