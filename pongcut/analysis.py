from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ttcut_worker.blurball_bounce import detect_blurball_bounce_frames
from ttcut_worker.blurball_models import load_blurball
from ttcut_worker.blurball_predictor import BlurBallPredictor
from ttcut_worker.device import resolve_device
from ttcut_worker.errors import DeviceError
from ttcut_worker.rallies import group_rallies
from ttcut_worker.types import RallySummary
from ttcut_worker.video import VideoInfo, probe_video, validate_video_path

from .assets import verify_models


@dataclass(frozen=True)
class AnalysisResult:
    video_path: Path
    width: int
    height: int
    fps: float | None
    duration: float
    rallies: tuple[RallySummary, ...]
    device: str


class _Progress:
    def __init__(self, callback=None):
        self.last: dict[str, int] = {}
        self.callback = callback

    def __call__(self, stage: str, current: int, total: int) -> None:
        if total <= 0:
            return
        percent = min(100, int(current * 100 / total))
        bucket = percent // 10
        if current not in (0, total) and bucket <= self.last.get(stage, -1):
            return
        self.last[stage] = bucket
        if self.callback is not None:
            self.callback(stage, current, total)
        print(f"{stage}: {percent}%", flush=True)


def _run_with_device(
    video_path: Path,
    info: VideoInfo,
    model_paths: dict[str, Path],
    device: str,
    progress: _Progress,
) -> AnalysisResult:
    print(f"tracking: full frame ({device})", flush=True)
    loaded = load_blurball(model_paths["blurball_best.pt"], device)
    predictor = BlurBallPredictor(loaded)

    def track_progress(current: int, total: int) -> None:
        progress("tracking", current, total)

    points, final_info, _stats = predictor.predict(
        video_path,
        progress_callback=track_progress,
    )
    print("detecting rallies: processing trajectory reversals", flush=True)
    bounce_frames = detect_blurball_bounce_frames(points)
    rallies = group_rallies(bounce_frames, points)
    duration = float(final_info.duration or info.duration or 0.0)
    print(f"detecting rallies: found {len(rallies)}", flush=True)
    return AnalysisResult(
        video_path=video_path,
        width=final_info.width,
        height=final_info.height,
        fps=final_info.fps or info.fps,
        duration=duration,
        rallies=rallies,
        device=device,
    )


def analyze(
    video_value: str | Path,
    *,
    device: str = "auto",
    progress_callback=None,
) -> AnalysisResult:
    video_path = validate_video_path(video_value)
    info = probe_video(video_path)
    model_paths = verify_models()
    selected_device = resolve_device(device).type
    progress = _Progress(progress_callback)
    try:
        return _run_with_device(video_path, info, model_paths, selected_device, progress)
    except (DeviceError, RuntimeError, NotImplementedError) as exc:
        if selected_device == "cpu" or device != "auto":
            raise
        print(f"{selected_device} failed ({exc}); retrying on CPU", flush=True)
        return _run_with_device(video_path, info, model_paths, "cpu", progress)
