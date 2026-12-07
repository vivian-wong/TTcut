#!/usr/bin/env python3
"""TTcut rally-detection diagnostic.

Runs the bundled worker pipeline directly (no Electron) so we can see what the
ball detector, bounce detector and rally grouper actually produce, and how the
result changes with confidence threshold and analysis frame rate.

Usage (from the repo root):

    .venv/bin/python scripts/diag_rallies.py IMG_4833.MOV

Options:
    --seconds 0:120     analyse only this source time range (default: whole file)
    --device auto|mps|cpu
    --out diag.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "worker"))
os.environ.setdefault("TTCUT_BLURBALL_WEIGHTS", str(ROOT / "resources/models/blurball_best.pt"))
os.environ.setdefault("TTCUT_TABLE_ANALYZE_WEIGHTS", str(ROOT / "resources/models/table_analyze.pt"))

import numpy as np  # noqa: E402
import torch  # noqa: E402
import cv2  # noqa: E402

from ttcut_worker.calibration import TableCalibration  # noqa: E402
from ttcut_worker.roi import AnalysisRoiConfig, build_analysis_roi, model_dimensions  # noqa: E402
from ttcut_worker.blurball_models import load_blurball  # noqa: E402
from ttcut_worker.blurball_predictor import (  # noqa: E402
    BLURBALL_MAX_DISPLACEMENT_PIXELS, BLURBALL_STEP, _OnlineTracker,
    _affine_transforms, _decode_heatmap, _prepare_frame,
)
from ttcut_worker.types import TrajectoryPoint  # noqa: E402
from ttcut_worker.rallies import group_rallies  # noqa: E402
import ttcut_worker.blurball_bounce as bb  # noqa: E402
import ttcut_worker.table_analyze as ta  # noqa: E402

# A hand-fitted calibration for IMG_4833.MOV, read off the video by eye.
HAND_FITTED = {
    "IMG_4833": {
        "top_left": [717.0, 539.0], "top_right": [1264.0, 573.0],
        "bottom_right": [976.0, 679.0], "bottom_left": [537.0, 633.0],
    },
}


def probe(path: Path) -> dict:
    out = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,pix_fmt",
        "-show_entries", "format=duration", "-of", "json", str(path),
    ], capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    stream = data["streams"][0]
    num, den = (float(v) for v in stream["avg_frame_rate"].split("/"))
    nnum, nden = (float(v) for v in stream["r_frame_rate"].split("/"))
    return {
        "width": int(stream["width"]), "height": int(stream["height"]),
        "fps": num / den, "nominal_fps": nnum / nden,
        "frame_count": int(stream.get("nb_frames") or 0) or None,
        "duration_seconds": float(data["format"]["duration"]),
        "pix_fmt": stream.get("pix_fmt"),
        "variable_frame_rate": abs(num / den - nnum / nden) > 1e-6,
    }


def auto_calibrate(path: Path, meta: dict, device: str) -> tuple[dict | None, str]:
    worker_meta = {
        "duration_seconds": meta["duration_seconds"], "fps": meta["fps"],
        "frame_count": meta["frame_count"], "variable_frame_rate": meta["variable_frame_rate"],
    }
    try:
        cal, _ = ta.analyze_table(str(path), os.environ["TTCUT_TABLE_ANALYZE_WEIGHTS"],
                                  device, worker_meta, lambda *a: None)
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"
    return {
        "top_left": list(cal.top_left), "top_right": list(cal.top_right),
        "bottom_right": list(cal.bottom_right), "bottom_left": list(cal.bottom_left),
    }, "ok"


def per_sample_calibration(path: Path, meta: dict, device: str) -> list[dict]:
    """Report what each of the five auto-calibration samples predicts."""
    worker_meta = {
        "duration_seconds": meta["duration_seconds"], "fps": meta["fps"],
        "frame_count": meta["frame_count"], "variable_frame_rate": meta["variable_frame_rate"],
    }
    rows: list[dict] = []
    try:
        samples, vinfo = ta._decode_sample_frames(str(path), worker_meta, lambda *a: None)
        model, dev, _ = ta._load_model(os.environ["TTCUT_TABLE_ANALYZE_WEIGHTS"], device)
        preds = ta._predict_samples(model, dev, samples, vinfo["width"], vinfo["height"], lambda *a: None)
    except Exception as exc:  # noqa: BLE001
        return [{"error": f"{type(exc).__name__}: {exc}"}]
    for pred in preds:
        row = {"label": pred["label"], "time_seconds": round(pred["time_seconds"], 3), "corners": {}}
        for index in ta.CORNER_INDICES:
            row["corners"][ta.KEYPOINT_LABELS[index]] = {
                "valid": bool(pred["valid"][index]),
                "xy": [round(float(v), 1) for v in pred["points"][index]],
                "activation": round(float(pred["activations"][index]), 3),
            }
        if all(pred["valid"][i] for i in ta.CORNER_INDICES):
            ordered = ta._order_corners(np.column_stack((pred["points"], pred["valid"].astype(float))))
            row["ordered"] = {k: [round(v, 1) for v in val] for k, val in ordered.items()}
            try:
                TableCalibration.from_points(vinfo["width"], vinfo["height"], ordered)
                row["usable"] = True
            except Exception as exc:  # noqa: BLE001
                row["usable"] = False
                row["reason"] = str(exc)
        else:
            row["usable"] = False
            row["reason"] = "missing corners"
        rows.append(row)
    return rows


def track(path: Path, calibration: TableCalibration, device: str, threshold: float,
          stride: int, start_frame: int, frame_count: int | None,
          batch_size: int) -> tuple[list[TrajectoryPoint], dict]:
    roi = build_analysis_roi(calibration, AnalysisRoiConfig())
    loaded = load_blurball(os.environ["TTCUT_BLURBALL_WEIGHTS"], device)
    capture = cv2.VideoCapture(str(path))
    width = int(round(capture.get(cv2.CAP_PROP_FRAME_WIDTH)))
    height = int(round(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    input_width, input_height = model_dimensions(roi, width, height)
    source_to_model, model_to_roi = _affine_transforms(roi.width, roi.height, input_width, input_height)
    if start_frame:
        capture.set(cv2.CAP_PROP_POS_FRAMES, float(start_frame))
    tracker = _OnlineTracker(BLURBALL_MAX_DISPLACEMENT_PIXELS)
    points: list[TrajectoryPoint] = []
    windows: list[tuple[np.ndarray, tuple]] = []
    buffered: list[tuple[np.ndarray, tuple[int, float]]] = []
    started = time.perf_counter()

    def prepare(frame):
        return _prepare_frame(frame[roi.y0:roi.y1, roi.x0:roi.x1], source_to_model,
                              input_width, input_height)

    def flush():
        nonlocal tracker
        if not windows:
            return
        tensor = torch.from_numpy(np.stack([w[0] for w in windows])).to(loaded.device)
        with torch.inference_mode():
            output = loaded.model(tensor)[0].sigmoid()
        heatmaps = output.float().cpu().numpy()
        for window_index, (_, metas) in enumerate(windows):
            for output_index, (sampled_index, seconds) in enumerate(metas):
                detections = _decode_heatmap(heatmaps[window_index, output_index], model_to_roi,
                                             roi.x0, roi.y0, threshold)
                selected = tracker.update(detections)
                if selected is None:
                    points.append(TrajectoryPoint(sampled_index, seconds, 0, 0, 0, "missing", 0.0, "decoder"))
                else:
                    x, y, score = selected
                    points.append(TrajectoryPoint(
                        sampled_index, seconds, 1, int(round(x)), int(round(y)),
                        "blurball", float(score), "decoder",
                    ).normalized(width, height))
        windows.clear()

    decoded = 0
    sampled = 0
    while frame_count is None or decoded < frame_count:
        ok, frame = capture.read()
        if not ok:
            break
        if decoded % stride == 0:
            seconds = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            buffered.append((prepare(frame), (sampled, seconds)))
            sampled += 1
            if len(buffered) == BLURBALL_STEP:
                windows.append((np.concatenate([b[0] for b in buffered], axis=0),
                                tuple(b[1] for b in buffered)))
                buffered = []
                if len(windows) == batch_size:
                    flush()
        decoded += 1
    if buffered:
        frames = [b[0] for b in buffered]
        while len(frames) < BLURBALL_STEP:
            frames.append(frames[-1])
        windows.append((np.concatenate(frames, axis=0), tuple(b[1] for b in buffered)))
    flush()
    capture.release()
    elapsed = time.perf_counter() - started
    detected = sum(p.visibility for p in points)
    return points, {
        "model_input": [input_width, input_height],
        "roi": list(roi.bbox),
        "analysed_frames": len(points),
        "source_frames": decoded,
        "detected_frames": detected,
        "detection_rate": round(detected / max(1, len(points)), 4),
        "seconds": round(elapsed, 1),
        "analysis_fps": round(len(points) / elapsed, 1) if elapsed else 0.0,
    }


def load_ground_truth() -> list[tuple[float, float]]:
    """BetterPlay clip boundaries recovered by fingerprint alignment, if present."""
    path = ROOT / "dataset" / "annotations" / "legacy" / "betterplay_segments.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text())
    clips = data.get("clips") or data.get("segments") or []
    return [(float(c["source_start_seconds"]), float(c["source_end_seconds"])) for c in clips]


def score_against(rallies: list[dict], truth: list[tuple[float, float]],
                  window: tuple[float, float]) -> dict:
    """Recall, false positives and clip coverage against the ground-truth clips.

    A BetterPlay clip carries roughly 2s of pre-roll and a little post-roll, so
    a perfectly detected rally covers only about two thirds of its clip; read
    coverage as a relative measure between configurations, not as a percentage
    to drive to 100.
    """
    clips = [c for c in truth if c[0] < window[1] and c[1] > window[0]]
    if not clips:
        return {}
    found = [(r["start"], r["end"]) for r in rallies
             if r["end"] > window[0] and r["start"] < window[1]]
    hit, coverage = [], []
    for clip in clips:
        overlapping = [f for f in found if f[0] < clip[1] and f[1] > clip[0]]
        if not overlapping:
            continue
        hit.append(clip)
        covered = sum(max(0.0, min(f[1], clip[1]) - max(f[0], clip[0])) for f in overlapping)
        coverage.append(covered / (clip[1] - clip[0]))
    false_positives = [f for f in found if not any(f[0] < c[1] and f[1] > c[0] for c in clips)]
    return {
        "truth_clips": len(clips),
        "clips_hit": len(hit),
        "recall": round(len(hit) / len(clips), 4),
        "false_positives": len(false_positives),
        "median_clip_coverage": round(float(np.median(coverage)), 4) if coverage else 0.0,
        "missed_clips": [[round(c[0], 2), round(c[1], 2)] for c in clips if c not in hit],
    }


def summarise(points, calibration) -> dict:
    bounce_frames = bb.detect_blurball_bounce_frames(points, calibration)
    rallies = group_rallies(bounce_frames, points)
    by_frame = {p.frame: p for p in points}
    return {
        "bounces": len(bounce_frames),
        "bounce_times": [round(by_frame[f].time, 3) for f in bounce_frames],
        "rallies": [
            {"start": round(r.start_time, 3), "end": round(r.end_time, 3), "bounces": r.bounce_count}
            for r in rallies
        ],
        "rally_count": len(rallies),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("video")
    parser.add_argument("--seconds", default=None, help="START:END source seconds")
    parser.add_argument("--device", default="auto", choices=["auto", "mps", "cpu"])
    parser.add_argument("--out", default=None)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--skip-auto-calibration", action="store_true")
    args = parser.parse_args()

    path = Path(args.video)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    meta = probe(path)
    report: dict = {"video": str(path), "probe": meta, "torch": torch.__version__,
                    "opencv": cv2.__version__, "requested_device": args.device}
    print(json.dumps(meta, indent=2), flush=True)

    start_frame = 0
    frame_count = None
    if args.seconds:
        a, b = (float(v) for v in args.seconds.split(":"))
        start_frame = int(round(a * meta["fps"] / 3)) * 3
        frame_count = int(round((b - a) * meta["fps"]))
    report["window"] = {"start_frame": start_frame, "frame_count": frame_count}

    if not args.skip_auto_calibration:
        print("\n== automatic calibration ==", flush=True)
        auto, status = auto_calibrate(path, meta, "cpu")
        report["auto_calibration"] = {"points": auto, "status": status}
        print(status, json.dumps(auto), flush=True)
        report["auto_calibration_samples"] = per_sample_calibration(path, meta, "cpu")
        for row in report["auto_calibration_samples"]:
            print("  sample", row.get("label"), "usable=", row.get("usable"), row.get("reason", ""), flush=True)

    calibrations: dict[str, dict] = {}
    key = next((k for k in HAND_FITTED if k in path.stem), None)
    if key:
        calibrations["hand_fitted"] = HAND_FITTED[key]
    if report.get("auto_calibration", {}).get("points"):
        calibrations["automatic"] = report["auto_calibration"]["points"]
    if not calibrations:
        print("No usable calibration; pass a video with a hand-fitted entry or fix auto calibration.")
        return 2

    truth = load_ground_truth()
    report["ground_truth_clips"] = len(truth)
    if truth:
        print(f"\nground truth: {len(truth)} BetterPlay clips", flush=True)

    stride_for_30fps = max(1, int(round(meta["fps"] / 30.0)))
    configs = [
        ("thr0.70_stride1", 0.70, 1),
        ("thr0.70_stride%d" % stride_for_30fps, 0.70, stride_for_30fps),
        ("thr0.60_stride%d" % stride_for_30fps, 0.60, stride_for_30fps),
        ("thr0.50_stride%d" % stride_for_30fps, 0.50, stride_for_30fps),
        ("thr0.40_stride%d" % stride_for_30fps, 0.40, stride_for_30fps),
        ("thr0.35_stride%d" % stride_for_30fps, 0.35, stride_for_30fps),
    ]
    seen = set()
    report["runs"] = []
    for cal_name, points_dict in calibrations.items():
        calibration = TableCalibration.from_points(meta["width"], meta["height"], points_dict)
        for label, threshold, stride in configs:
            if (cal_name, label) in seen:
                continue
            seen.add((cal_name, label))
            print(f"\n== {cal_name} / {label} ==", flush=True)
            points, stats = track(path, calibration, args.device, threshold, stride,
                                  start_frame, frame_count, args.batch_size)
            result = summarise(points, calibration)
            row = {"calibration": cal_name, "config": label, "threshold": threshold,
                   "stride": stride, **stats, **result}
            if truth:
                a = start_frame / meta["fps"]
                b = a + (frame_count / meta["fps"] if frame_count else meta["duration_seconds"])
                row["vs_ground_truth"] = score_against(result["rallies"], truth, (a, b))
            report["runs"].append(row)
            print(json.dumps({k: v for k, v in row.items() if k not in ("bounce_times", "rallies")}, indent=2)[:2000], flush=True)

    if truth:
        print(f"\n{'configuration':<30} {'rallies':>7} {'recall':>7} {'false':>6} {'coverage':>9}", flush=True)
        for row in report["runs"]:
            g = row.get("vs_ground_truth") or {}
            if not g:
                continue
            print(f"{row['calibration']}/{row['config']:<18} {row['rally_count']:7d} "
                  f"{g['recall']*100:6.0f}% {g['false_positives']:6d} {g['median_clip_coverage']*100:8.0f}%",
                  flush=True)

    out = Path(args.out) if args.out else ROOT / f"diag_{path.stem}.json"
    out.write_text(json.dumps(report, indent=2))
    print("\nwrote", out, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
