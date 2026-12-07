#!/usr/bin/env python3
"""Run the real BlurBall pipeline once and cache the trajectory, so the segmenter can be
tuned offline in seconds instead of re-decoding 27 minutes of video for every experiment.

    .venv/bin/python scripts/rally_cache.py --video IMG_4833.MOV --calibration-preset IMG_4833

This deliberately calls ``BlurBallPredictor.predict`` the same way ``worker.py`` does — the
inline predictor loop in ``scripts/diag_rallies.py`` builds ``_OnlineTracker`` without the
ball column, so it measures a different pipeline than the product.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKER_ROOT = PROJECT_ROOT / "worker"
if str(WORKER_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKER_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from rally_eval.io import sha256  # noqa: E402
from ttcut_worker.blurball_bounce import detect_blurball_bounce_frames  # noqa: E402
from ttcut_worker.blurball_models import load_blurball  # noqa: E402
from ttcut_worker.blurball_predictor import BlurBallPredictor  # noqa: E402
from ttcut_worker.calibration import TableCalibration  # noqa: E402
from ttcut_worker import roi as roi_module  # noqa: E402
from ttcut_worker.roi import AnalysisRoiConfig, build_analysis_roi  # noqa: E402
from ttcut_worker.video import analysis_frame_stride  # noqa: E402

DEFAULT_WEIGHTS = PROJECT_ROOT / "resources" / "models" / "blurball_best.pt"
DEFAULT_OUT = PROJECT_ROOT / "artifacts" / "rally-cache"

# Hand-fitted calibrations, read off the video by eye. Mirrors scripts/diag_rallies.py.
CALIBRATION_PRESETS = {
    "IMG_4833": {
        "video_width": 1920, "video_height": 1080,
        "points": {
            "top_left": [717.0, 539.0], "top_right": [1264.0, 573.0],
            "bottom_right": [976.0, 679.0], "bottom_left": [537.0, 633.0],
        },
    },
}

# Changing any of these changes the trajectory, so their content is part of the cache key.
PIPELINE_SOURCES = ("blurball_predictor.py", "roi.py", "video.py", "blurball_model.py")
BOUNCE_SOURCES = ("blurball_bounce.py", "calibration.py")


def _digest(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _source_hashes(names) -> dict:
    return {name: sha256(WORKER_ROOT / "ttcut_worker" / name)[:16] for name in names}


def build_calibration(args, parser) -> TableCalibration:
    if args.calibration_preset:
        preset = CALIBRATION_PRESETS[args.calibration_preset]
        return TableCalibration.from_points(
            preset["video_width"], preset["video_height"], preset["points"])
    if args.calibration:
        payload = json.loads(Path(args.calibration).read_text())
        value = payload.get("calibration", payload)
        return TableCalibration.from_points(
            value["video_width"], value["video_height"], value["points"])
    parser.error("one of --calibration or --calibration-preset is required")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--calibration-preset", choices=sorted(CALIBRATION_PRESETS))
    parser.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--confidence-threshold", type=float, default=0.5)
    parser.add_argument("--roi-model-scale", type=float,
                        help="override the product's by-resolution BlurBall ROI scale")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--refresh-bounces", action="store_true",
                        help="recompute bounces from a cached trajectory and exit")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    video = args.video.resolve()
    if not video.is_file():
        parser.error(f"missing video: {video}")
    calibration = build_calibration(args, parser)
    roi_module.ROI_MODEL_SCALE_OVERRIDE = args.roi_model_scale
    roi = build_analysis_roi(calibration, AnalysisRoiConfig())
    scale = round(roi_module.roi_model_scale(roi), 4)

    stat = video.stat()
    key = _digest({
        "video": [str(video), stat.st_size, stat.st_mtime_ns],
        "weights": sha256(args.weights),
        "confidence_threshold": args.confidence_threshold,
        "roi": asdict(roi),
        # Absent at the original 1.25 so caches made before the scale varied keep their keys.
        **({"roi_model_scale": scale} if scale != 1.25 else {}),
        "calibration": list(calibration.points),
        "sources": _source_hashes(PIPELINE_SOURCES),
    })[:12]
    args.out.mkdir(parents=True, exist_ok=True)
    trajectory_path = args.out / f"{video.stem}-{key}.trajectory.npz"
    meta_path = args.out / f"{video.stem}-{key}.meta.json"

    if trajectory_path.is_file() and not args.force and not args.refresh_bounces:
        print(f"cache hit: {trajectory_path.name}")
        return 0

    if args.refresh_bounces:
        if not trajectory_path.is_file():
            parser.error(f"no cached trajectory to refresh: {trajectory_path}")
        points = load_points(trajectory_path)
        meta = json.loads(meta_path.read_text())
    else:
        print(f"decoding {video.name} ...", flush=True)
        started = time.perf_counter()
        loaded = load_blurball(args.weights, args.device)
        predictor = BlurBallPredictor(loaded, confidence_threshold=args.confidence_threshold)
        stride = analysis_frame_stride(_probe_fps(video))
        raw, info, stats = predictor.predict(video, analysis_roi=roi, frame_stride=stride)
        elapsed = time.perf_counter() - started
        print(f"  {len(raw)} analysed frames in {elapsed:.1f}s "
              f"({sum(p.visibility for p in raw)} visible), stride {stride}", flush=True)
        np.savez_compressed(
            trajectory_path,
            frame=np.array([p.frame for p in raw], dtype=np.int32),
            time=np.array([p.time for p in raw], dtype=np.float32),
            visibility=np.array([p.visibility for p in raw], dtype=np.uint8),
            x=np.array([p.x for p in raw], dtype=np.int16),
            y=np.array([p.y for p in raw], dtype=np.int16),
            confidence=np.array([p.confidence for p in raw], dtype=np.float16),
        )
        points = raw
        meta = {
            "video": str(video), "video_stem": video.stem,
            "cache_key": key,
            "confidence_threshold": args.confidence_threshold,
            "roi_model_scale": scale,
            "frame_stride": stride,
            "decode_seconds": round(elapsed, 2),
            "calibration": {
                "video_width": calibration.video_width,
                "video_height": calibration.video_height,
                "points": {
                    "top_left": list(calibration.top_left),
                    "top_right": list(calibration.top_right),
                    "bottom_right": list(calibration.bottom_right),
                    "bottom_left": list(calibration.bottom_left),
                },
            },
            "video_info": {
                "fps": info.fps,
                "duration_seconds": info.duration,
                "decoded_frame_count": info.decoded_frame_count,
                "source_frame_count": info.source_frame_count,
                "frame_stride": info.frame_stride,
            },
            "stats": asdict(stats),
            "analysis_roi": asdict(roi),
            "pipeline_sources": _source_hashes(PIPELINE_SOURCES),
        }

    started = time.perf_counter()
    bounces = detect_blurball_bounce_frames(points, calibration)
    meta["bounce_frames"] = list(bounces)
    meta["bounce_seconds"] = round(time.perf_counter() - started, 2)
    meta["bounce_sources"] = _source_hashes(BOUNCE_SOURCES)
    if args.calibration:
        calibration_payload = json.loads(Path(args.calibration).read_text())
        if isinstance(calibration_payload.get("table_analysis"), dict):
            meta["table_analysis"] = calibration_payload["table_analysis"]
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    print(f"  {len(bounces)} bounces -> {meta_path.name}")
    print(f"wrote {trajectory_path.name} ({trajectory_path.stat().st_size / 1e6:.2f} MB)")
    return 0


def _probe_fps(video: Path) -> float:
    import subprocess
    out = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", str(video),
    ], capture_output=True, text=True, check=True).stdout.strip().rstrip(",")
    num, den = (float(v) for v in out.split("/"))
    return num / den


def load_points(trajectory_path: Path):
    """Rebuild TrajectoryPoints from a cache so the segmenter under test is the shipped one."""
    from ttcut_worker.types import TrajectoryPoint
    data = np.load(trajectory_path)
    return [
        TrajectoryPoint(
            frame=int(f), time=float(t), visibility=int(v), x=int(px), y=int(py),
            source="blurball" if v else "missing", confidence=float(c),
        )
        for f, t, v, px, py, c in zip(
            data["frame"], data["time"], data["visibility"],
            data["x"], data["y"], data["confidence"])
    ]


if __name__ == "__main__":
    raise SystemExit(main())
