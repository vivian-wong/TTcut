"""Fitted constants for the rally segmenter.

The frame classifiers were fitted against `IMG_4833.MOV` (107 BetterPlay rallies).
The optional pose clip filter additionally uses two human-labeled matches. Frame-fit
validation is recorded below; clip-filter development and its validation limits are in
docs/auto-clipping-2026-10-02.md. Refit with scripts/rally_fit.py or fit_clip_filter.py.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

from .rally_features import FEATURE_NAMES, POSE_AUGMENTED_FEATURE_NAMES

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
class ClipFilterParams:
    """Logistic clip score: log1p(raw duration), then mean frame features."""
    feature_mean: tuple[float, ...]
    feature_scale: tuple[float, ...]
    weights: tuple[float, ...]
    intercept: float
    threshold: float

    def __post_init__(self) -> None:
        if not self.weights or not (len(self.weights) == len(self.feature_mean)
                                    == len(self.feature_scale)):
            raise ValueError("clip filter arrays must have the same nonzero length")
        if not all(math.isfinite(v) for v in (*self.feature_mean, *self.feature_scale,
                                               *self.weights, self.intercept, self.threshold)):
            raise ValueError("clip filter parameters must be finite")
        if any(v <= 0 for v in self.feature_scale):
            raise ValueError("clip filter scales must be positive")


@dataclass(frozen=True)
class RallyParams:
    """Weights are in `feature_names` order, over standardised features."""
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
    feature_names: tuple[str, ...] = FEATURE_NAMES
    clip_filter: ClipFilterParams | None = None
    recovery_exit_penalty: float | None = None
    recovery_min_play_seconds: float | None = None

    @classmethod
    def from_dict(cls, value: dict) -> "RallyParams":
        values = {k: tuple(v) if isinstance(v, list) else v for k, v in value.items()}
        if isinstance(values.get("clip_filter"), dict):
            values["clip_filter"] = ClipFilterParams(**{
                k: tuple(v) if isinstance(v, list) else v
                for k, v in values["clip_filter"].items()})
        return cls(**values)

    @property
    def uses_pose(self) -> bool:
        return self.feature_names != FEATURE_NAMES

    def __post_init__(self) -> None:
        recovery = (self.recovery_exit_penalty, self.recovery_min_play_seconds)
        if any(v is not None for v in recovery):
            if not all(v is not None and math.isfinite(v) and v >= 0 for v in recovery):
                raise ValueError("recovery requires finite non-negative penalty and duration")
            if recovery[0] > self.exit_penalty or recovery[1] > self.min_play_seconds:
                raise ValueError("recovery must not be stricter than the main pass")
        if self.clip_filter and len(self.clip_filter.weights) != len(self.feature_names) + 1:
            raise ValueError("clip filter must cover duration and every frame feature")
        for name in ("feature_mean", "feature_scale", "weights"):
            if len(getattr(self, name)) != len(self.feature_names):
                raise ValueError(f"{name} must have {len(self.feature_names)} entries")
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
    # BetterPlay's clip settings: 2 s before the serve, 1.5 s after the rally ends.
    lead_in_seconds=2.0,
    lead_out_seconds=1.5,
)

# The same segmenter with five player-pose features (ttcut_worker.pose), used whenever pose
# extraction succeeds. Fitted by scripts/rally_fit.py on 2026-09-28, same video and ground
# truth, pose fixture IMG_4833.pose.npz, --recall-bias 1.0.
#   held-out (5-fold, stitched): 0 of 107 rallies missed, 8 junk clips, 8 split, 1 merged
#   ball-only above, same folds:   3 of 107 missed,      6 junk clips, 7 split, 1 merged
#   5-fold held-out frame IoU: mean 0.8266 (ball-only 0.8183); whole-video 0.8284 (0.8292)
# The three rallies ball-only misses are ones the ball detector barely sees: gt008, where the
# near player hides the ball; gt097, a serve tossed and never struck, which puts no ball on
# the table at all; and gt093. Players moving is visible in all three.
# The recall bias is added to the intercept after fitting. Without it the fit takes pose as
# licence to be stricter -- 1 junk clip, but 5 missed -- which is the wrong trade: a junk clip
# is deleted in a second, a missing rally is silently gone.
BASE_POSE_RALLY_PARAMS = RallyParams(
    feature_mean=(0.190398, 0.435804, 0.318039, 2.716933, 0.356121, 0.187364,
                  0.721302, 1.211804, 0.394428, -0.414586, 0.853067),
    feature_scale=(0.29729, 0.693242, 0.275778, 2.965899, 0.577626, 0.261953,
                   0.416343, 0.427757, 0.261796, 0.284261, 0.313042),
    # POSE_AUGMENTED_FEATURE_NAMES order: the six ball features, then both_wrist_speed,
    # max_wrist_speed, both_body_speed, max_arm_raise, both_present
    weights=(0.470004, 0.487042, -0.004868, 0.057546, 1.636142, 0.40563,
             0.102942, 0.916938, 0.686852, 0.973264, 0.355084),
    intercept=-1.073039,
    enter_penalty=0.0,
    exit_penalty=32.0,
    min_play_seconds=1.00,
    min_gap_seconds=0.10,
    # BetterPlay's clip settings: 2 s before the serve, 1.5 s after the rally ends.
    lead_in_seconds=2.0,
    lead_out_seconds=1.5,
    feature_names=POSE_AUGMENTED_FEATURE_NAMES,
)

# Whole-clip rejection fitted on IMG_4833 and two user-labeled matches (2026-10-02).
# Keep a permissive candidate pass so short points reach the clip classifier.
# Feature order: log1p(unpadded seconds), then POSE_AUGMENTED_FEATURE_NAMES means.
# Reproduce with scripts/fit_clip_filter.py; see docs/auto-clipping-2026-10-02.md.
POSE_RALLY_PARAMS = replace(
    BASE_POSE_RALLY_PARAMS,
    recovery_exit_penalty=16.0,
    recovery_min_play_seconds=0.5,
    clip_filter=ClipFilterParams(
        feature_mean=(
            1.351448892, 0.39273878, 1.191248858, 0.583136591,
            5.755039816, 0.803648033, 0.346983187, 0.976334101,
            1.539560087, 0.570811937, -0.290359984, 0.858723364,
        ),
        feature_scale=(
            0.415381098, 0.249363633, 0.768249216, 0.20055305,
            2.057548122, 0.449875272, 0.180878757, 0.276996909,
            0.269698266, 0.233170252, 0.155122054, 0.213793631,
        ),
        weights=(
            1.237821726, 0.811408725, -0.689925799, 1.160487106,
            0.862212748, 0.204402674, 0.906011799, 0.366648689,
            0.586872315, 0.061383123, 0.297218093, 0.043546351,
        ),
        intercept=3.126004654,
        threshold=-1.0,
    ),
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
