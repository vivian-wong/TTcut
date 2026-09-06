"""Fitted constants for the rally segmenter.

Every number here was fitted against one video (`IMG_4833.MOV`, 107 rallies recovered from a
BetterPlay AI cut).  The honest generalisation estimate is the cross-validated fold mean, not
the whole-video score; both are recorded below.  Re-fit with `scripts/rally_fit.py`.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .rally_features import FEATURE_NAMES

# The ground truth's smallest gap between two rallies is 0.48s, so anything at or above that
# would silently fuse a real pair. The fitter's search is capped here.
MAX_MIN_GAP_SECONDS = 0.40
# Padding may never close a gap below this. Comfortably under the 0.48s floor above.
MIN_OUTPUT_GAP_SECONDS = 0.30

LEGACY_RALLY_MAX_GAP_SECONDS = 3.0

# Deliberately absent: a minimum bounce count. Measured on IMG_4833 (2026-09-06), requiring
# bounce_count >= 2 raised frame IoU 0.8292 -> 0.8402 and cut junk clips from 6 to 2, but took
# missed rallies from 2 to 5, and it regressed in one of five folds. A spurious clip is deleted
# in a second; a rally dropped from the export is invisible and unrecoverable. Higher
# thresholds are far worse: >= 3 misses 19, >= 4 misses 40.


@dataclass(frozen=True)
class RallyParams:
    """Weights are in FEATURE_NAMES order, over standardised features."""
    feature_mean: tuple[float, ...]
    feature_scale: tuple[float, ...]
    weights: tuple[float, ...]
    intercept: float
    enter_penalty: float
    exit_penalty: float
    min_play_seconds: float
    min_gap_seconds: float
    lead_in_seconds: float
    lead_out_seconds: float

    def __post_init__(self) -> None:
        for name in ("feature_mean", "feature_scale", "weights"):
            if len(getattr(self, name)) != len(FEATURE_NAMES):
                raise ValueError(f"{name} must have {len(FEATURE_NAMES)} entries")
        if self.min_gap_seconds > MAX_MIN_GAP_SECONDS:
            raise ValueError(
                f"min_gap_seconds {self.min_gap_seconds} would fuse rallies that the ground "
                f"truth separates by 0.48s; cap is {MAX_MIN_GAP_SECONDS}")


# Fitted by scripts/rally_fit.py on 2026-09-05 against IMG_4833_rallies_betterplay.json
# (107 rallies recovered from a BetterPlay AI cut of IMG_4833.MOV), cache c2d54175de0d.
#   5-fold held-out frame IoU: mean 0.8183, min 0.8064, max 0.8359, spread 0.0295
#   whole-video frame IoU:     0.8292  (optimistic -- the fold mean is the honest number)
# Baseline before this work, same metric: 0.5238.
DEFAULT_RALLY_PARAMS = RallyParams(
    feature_mean=(0.190398, 0.435804, 0.318039, 2.716933, 0.356121, 0.187364),
    feature_scale=(0.29729, 0.693242, 0.275778, 2.965899, 0.577626, 0.261953),
    # FEATURE_NAMES order: side_balance, cross_rate, visible_frac,
    #                      log_speed, bounce_rate, over_table_frac
    weights=(0.432573, 0.396462, -0.062802, 0.218174, 2.107708, 0.386569),
    intercept=-1.530316,
    # Asymmetric by fit: entering play is free, leaving it is expensive. That is what stops a
    # rally from being split when the ball detector loses it mid-point, and it does the job
    # min_play_seconds was doing in an earlier fit -- but without deleting short real rallies.
    enter_penalty=0.0,
    exit_penalty=16.0,
    min_play_seconds=0.0,
    min_gap_seconds=0.10,
    # BetterPlay's padding convention, not a property of the sport. Retarget these two numbers
    # to change whose editorial taste the output matches.
    lead_in_seconds=1.80,
    lead_out_seconds=1.55,
)

# Stage 1 of two-stage analysis only produces intervals for stage 2 to refine, so it must not
# tighten anything: a narrower interval starves stage 2 of the frames it needs.
RECALL_BIASED_RALLY_PARAMS = replace(
    DEFAULT_RALLY_PARAMS,
    enter_penalty=1.0,
    min_play_seconds=0.0,
    lead_in_seconds=0.0,
    lead_out_seconds=0.0,
)
