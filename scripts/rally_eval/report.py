"""One-screenful text rendering of a scoring run."""
from __future__ import annotations

from . import metrics


def evaluate(pred, gt, duration_seconds: float, fps: float = metrics.DEFAULT_FPS,
             thresholds=(0.3, 0.5, 0.7)) -> dict:
    matched = metrics.match(pred, gt)
    return {
        "pred_count": len(pred),
        "gt_count": len(gt),
        "duration_seconds": duration_seconds,
        "fps": fps,
        "frame": metrics.frame_scores(pred, gt, duration_seconds, fps),
        "budget": metrics.error_budget(pred, gt, duration_seconds, fps),
        "tiou": metrics.match_scores(matched, len(pred), len(gt), thresholds),
        "boundary": metrics.boundary_errors(pred, gt, matched),
        "structure": metrics.structure(pred, gt),
    }


def render(result: dict, title: str = "") -> str:
    frame, budget = result["frame"], result["budget"]
    lines = []
    if title:
        lines.append(title)
    lines.append(
        f"frame        IoU {frame['iou']:.4f}  P {frame['precision']:.4f}  R {frame['recall']:.4f}"
        f"   pred {frame['pred_seconds']:.1f}s  gt {frame['gt_seconds']:.1f}s"
    )
    lines.append(
        f"budget       hit {budget['intersection_seconds']:.1f}"
        f" | fp: pure {budget['fp_pure_seconds']:.1f}"
        f"  merge-gap {budget['fp_merge_gap_seconds']:.1f}"
        f"  edge {budget['fp_edge_seconds']:.1f}"
        f" | fn: head {budget['fn_head_seconds']:.1f}"
        f"  tail {budget['fn_tail_seconds']:.1f}"
        f"  hole {budget['fn_hole_seconds']:.1f}"
        f"  uncovered {budget['fn_uncovered_seconds']:.1f}"
    )
    for threshold, scores in result["tiou"].items():
        lines.append(
            f"tIoU@{threshold}    P {scores['precision']:.3f}  R {scores['recall']:.3f}"
            f"   matched {scores['matched']:>4}/{result['gt_count']}"
        )
    boundary = result["boundary"]
    if boundary.get("count"):
        start, end = boundary["start"], boundary["end"]
        lines.append(
            f"boundary     start {start['median']:+.2f}s (p10 {start['p10']:+.2f}"
            f" p90 {start['p90']:+.2f}, sd {start['sd']:.2f})"
            f"   end {end['median']:+.2f}s (p10 {end['p10']:+.2f}"
            f" p90 {end['p90']:+.2f}, sd {end['sd']:.2f})"
        )
    structure = result["structure"]
    lines.append(
        f"structure    merges {structure['merges']} {structure['merge_spans'] or ''}"
        f"  splits {structure['splits']}"
        f"  fp {structure['false_positives']} ({structure['false_positives_under_2s']} under 2s)"
        f"  missed {structure['misses']}"
        f"  rallies {result['pred_count']} vs {result['gt_count']}"
    )
    return "\n".join(lines)
