"""Scoring for rally segmentation against a ground-truth interval list.

Kept out of ``worker/ttcut_worker`` on purpose: ``scripts/stage-worker.mjs`` copies that
directory into the shipped runtime, and none of this belongs in the installer.
"""
from .metrics import (
    Intervals,
    boundary_errors,
    error_budget,
    fold_bounds,
    frame_scores,
    match,
    structure,
    to_mask,
)

__all__ = [
    "Intervals", "boundary_errors", "error_budget", "fold_bounds",
    "frame_scores", "match", "structure", "to_mask",
]
