#!/usr/bin/env python3
"""Fit a conservative whole-clip filter from cached ball/pose signals and rally labels.

Manifest paths are relative to the repository root. Reproduction:
  .venv/bin/python scripts/fit_clip_filter.py \
    --manifest worker/tests/fixtures/rally/clip-filter-training.json \
    --out artifacts/match5/clip-filter-fit.json

The frame classifier is frozen. Five contiguous folds with a five-second training
exclusion band measure the additional clip filter; they do not revalidate the
pretrained frame classifier or undo hyperparameter selection on these matches.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'worker'))
from rally_cache import load_points
from rally_eval import io, metrics
from rally_fit import fit_logistic
from ttcut_worker.calibration import TableCalibration
from ttcut_worker.pose import PoseSignals
from ttcut_worker.rally_features import RallyFeatures, rally_features
from ttcut_worker.rally_params import BASE_POSE_RALLY_PARAMS, ClipFilterParams
from ttcut_worker.rally_segmenter import clip_features, segment
from ttcut_worker.table_geometry import resolve_net_geometry

CANDIDATE_PARAMS = replace(BASE_POSE_RALLY_PARAMS, recovery_exit_penalty=16.0,
                           recovery_min_play_seconds=0.5)


@dataclass
class Match:
    name: str
    features: RallyFeatures
    truth: list
    duration: float
    clips: list
    matrix: np.ndarray
    labels: np.ndarray
    provenance: dict


def load_match(entry: dict) -> Match:
    paths = {key: ROOT / entry[key] for key in ('cache', 'gt', 'pose')}
    meta = json.loads(paths['cache'].read_text())
    trajectory = paths['cache'].with_name(paths['cache'].name.replace('.meta.json', '.trajectory.npz'))
    cal = meta['calibration']
    calibration = TableCalibration.from_points(cal['video_width'], cal['video_height'], cal['points'])
    features = rally_features(load_points(trajectory), meta['bounce_frames'], calibration,
                              resolve_net_geometry(calibration, meta.get('table_analysis')),
                              PoseSignals.load(paths['pose']))
    truth, gt_meta = io.load_intervals(paths['gt'])
    duration = float(gt_meta.get('source_duration_seconds') or meta['video_info']['duration_seconds'])
    raw = segment(features, replace(CANDIDATE_PARAMS, lead_in_seconds=0, lead_out_seconds=0), duration)
    clips = segment(features, CANDIDATE_PARAMS, duration)
    matrix = clip_features(features, raw, CANDIDATE_PARAMS.feature_names)
    labels = np.array([any(min(b, v) - max(a, u) > .2 for u, v in truth) for a, b in clips])
    provenance = {key: {'path': str(path.relative_to(ROOT)), 'sha256': io.sha256(path)}
                  for key, path in {**paths, 'trajectory': trajectory}.items()}
    return Match(entry['name'], features, truth, duration, clips, matrix, labels, provenance)


def fit(matrix: np.ndarray, labels: np.ndarray) -> ClipFilterParams:
    if len(matrix) < 2 or len(np.unique(labels)) != 2:
        raise ValueError('fitting requires both real and rejected candidate clips')
    mean, scale = matrix.mean(axis=0), matrix.std(axis=0)
    scale[scale < 1e-6] = 1.0
    weights = fit_logistic((matrix - mean) / scale, labels, l2=1.0)
    return ClipFilterParams(tuple(mean), tuple(scale), tuple(weights[:-1]), float(weights[-1]), -1.0)


def score(clips, match: Match) -> dict:
    paired = metrics.match(clips, match.truth)
    return {'clips': len(clips), 'rallies': len(match.truth),
            **metrics.frame_scores(clips, match.truth, match.duration),
            **metrics.structure(clips, match.truth),
            'matched_at_half_iou': sum(value >= .5 for _, _, value in paired),
            'boundaries': metrics.boundary_errors(clips, match.truth, paired)}


def blocked_validation(matches: list[Match], folds: int = 5, guard: float = 5.0) -> dict:
    report = {}
    for held_index, match in enumerate(matches):
        prediction = []
        for fold in range(folds):
            low, high = match.duration * fold / folds, match.duration * (fold + 1) / folds
            matrices, targets = [], []
            for index, other in enumerate(matches):
                keep = (np.array([b < low - guard or a > high + guard for a, b in other.clips])
                        if index == held_index else np.ones(len(other.clips), dtype=bool))
                matrices.append(other.matrix[keep])
                targets.append(other.labels[keep])
            model = fit(np.concatenate(matrices), np.concatenate(targets))
            odds = ((match.matrix - model.feature_mean) / model.feature_scale
                    @ np.asarray(model.weights) + model.intercept)
            prediction.extend(clip for clip, value in zip(match.clips, odds)
                              if low <= sum(clip) / 2 < high and value >= model.threshold)
        report[match.name] = score(prediction, match)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--check-manifest', type=Path, help='additional regression matches, excluded from fitting')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    matches = [load_match(entry) for entry in json.loads(args.manifest.read_text())]
    checks = ([load_match(entry) for entry in json.loads(args.check_manifest.read_text())]
              if args.check_manifest else [])
    model = fit(np.concatenate([m.matrix for m in matches]), np.concatenate([m.labels for m in matches]))
    params = replace(CANDIDATE_PARAMS, clip_filter=model)
    report = {'params': asdict(params), 'fitting': {'l2': 1.0, 'threshold': -1.0,
              'folds': 5, 'guard_seconds': 5.0, 'numpy': np.__version__,
              'python': sys.version, 'git_head': subprocess.check_output(
                  ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
              'git_dirty': bool(subprocess.check_output(
                  ['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip()),
              'sources': {name: io.sha256(ROOT / name) for name in (
                  'scripts/fit_clip_filter.py', 'scripts/rally_fit.py',
                  'worker/ttcut_worker/pose.py', 'worker/ttcut_worker/rally_features.py',
                  'worker/ttcut_worker/rally_segmenter.py', 'worker/ttcut_worker/rally_params.py')},
              'training_matches': [m.name for m in matches]},
              'inputs': {m.name: m.provenance for m in matches + checks},
              'baseline': {}, 'fitted': {}, 'blocked_cv': blocked_validation(matches)}
    for match in matches + checks:
        for name, config in [('baseline', BASE_POSE_RALLY_PARAMS), ('fitted', params)]:
            report[name][match.name] = score(segment(match.features, config, match.duration), match)
        before, after = report['baseline'][match.name], report['fitted'][match.name]
        print(f"{match.name}: misses {before['misses']} -> {after['misses']}; "
              f"extra {before['false_positives']} -> {after['false_positives']}; "
              f"IoU {before['iou']:.4f} -> {after['iou']:.4f}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
