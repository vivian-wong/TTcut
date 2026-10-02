from __future__ import annotations

import json
import math
import os
import sys
import traceback

from .blurball_bounce import detect_blurball_bounce_frames
from .blurball_models import load_blurball
from .blurball_predictor import BlurBallPredictor
from .analysis_intervals import REFINEMENT_EXPANSION_SECONDS, expanded_union_intervals
from .calibration import TableCalibration
from .pose import PoseUnavailable, extract_pose_signals
from .errors import InvalidRequestError, ModelResourceError, TableModelResourceError, WorkerError
from .roi import AnalysisRoiConfig, build_analysis_roi
from .rallies import group_rallies
from .rally_params import DEFAULT_RALLY_PARAMS, POSE_RALLY_PARAMS, RECALL_BIASED_RALLY_PARAMS
from .table_geometry import resolve_net_geometry
from .request import analysis_config, validate_request
from .table_analyze import analyze_table
from .video import analysis_frame_stride


def emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def analyze(request: dict) -> dict:
    task_id = request["task_id"]
    choice = request["calibration_choice"]
    table_analysis = None
    if choice["method"] == "automatic":
        table_weight_path = os.environ.get("TTCUT_TABLE_ANALYZE_WEIGHTS", "").strip()
        if not table_weight_path:
            raise TableModelResourceError("Bundled table analysis model path is not configured.")

        def table_progress(stage: str, current: int, total: int) -> None:
            percent = min(100.0, current / total * 100) if total else 0.0
            emit({
                "type": "progress", "task_id": task_id, "stage": stage,
                "current": current, "total": total, "percent": round(percent, 4),
            })

        calibration, table_analysis = analyze_table(
            request["video_path"],
            table_weight_path,
            request["device"],
            request["video_metadata"],
            table_progress,
        )
    else:
        calibration_value = choice["calibration"]
        calibration = TableCalibration.from_points(
            calibration_value["video_width"], calibration_value["video_height"], calibration_value["points"],
        )
        # The app finds the table in a separate step and hands its analysis over here. Without
        # it the net axis falls back to the outline's aspect, which picks the wrong axis when
        # the camera looks along the table from a corner.
        if choice["method"] == "precalibrated":
            table_analysis = choice.get("table_analysis")
    # Which table axis the net bisects. None means the geometry cannot be trusted, and
    # group_rallies falls back to the original bounce-gap grouping rather than segmenting on
    # a coordinate that may be inverted.
    net_geometry = resolve_net_geometry(calibration, table_analysis)
    analysis_roi = build_analysis_roi(calibration, AnalysisRoiConfig())
    emit({"type": "progress", "task_id": task_id, "stage": "load_model", "current": 0, "total": 1, "percent": 0.0})
    blurball_path = os.environ.get("TTCUT_BLURBALL_WEIGHTS", "").strip()
    if not blurball_path:
        raise ModelResourceError("Bundled BlurBall model path is not configured.")
    loaded = load_blurball(blurball_path, request["device"])
    emit({"type": "progress", "task_id": task_id, "stage": "load_model", "current": 1, "total": 1, "percent": 100.0})

    config = analysis_config(request)
    # BlurBall's bounce gates are expressed in pixels per analysed frame and are
    # tuned near 30 fps. High-frame-rate sources are sampled back into that range.
    frame_stride = analysis_frame_stride(request["video_metadata"]["fps"])

    def progress(stage: str):
        def callback(current: int, total: int) -> None:
            percent = min(99.9, current / total * 100) if total else 0.0
            emit({
                "type": "progress", "task_id": task_id, "stage": stage,
                "current": current, "total": total, "percent": round(percent, 4),
            })
        return callback

    if config["mode"] == "full":
        predictor = BlurBallPredictor(
            loaded,
            confidence_threshold=config["confidence_threshold"],
        )
        points, info, stats = predictor.predict(
            request["video_path"],
            progress_callback=progress("analysis"),
            analysis_roi=analysis_roi,
            frame_stride=frame_stride,
        )
        final_threshold = stats.confidence_threshold
        stages = [{
            "name": "full",
            "confidence_threshold": stats.confidence_threshold,
            "window_size": 3,
            "window_stride": 3,
            "retained_output": "all_window_frames",
        }]
        expansion_seconds = None
    else:
        predictor = BlurBallPredictor(
            loaded,
            confidence_threshold=config["stage1_confidence_threshold"],
        )
        stage1_points, stage1_info, stage1_stats = predictor.predict(
            request["video_path"],
            progress_callback=progress("candidate_analysis"),
            analysis_roi=analysis_roi,
            frame_stride=frame_stride,
        )
        stage1_bounce_frames = detect_blurball_bounce_frames(stage1_points, calibration)
        duration = float(stage1_info.duration or 0.0)
        # These rallies exist only to tell stage 2 where to look, so they use the
        # recall-biased preset: a tighter interval would starve the refinement pass.
        stage1_rallies = group_rallies(
            stage1_bounce_frames, stage1_points,
            calibration=calibration, net_geometry=net_geometry,
            params=RECALL_BIASED_RALLY_PARAMS, duration_seconds=duration,
        )
        intervals = expanded_union_intervals(
            stage1_rallies,
            duration,
            REFINEMENT_EXPANSION_SECONDS,
        ) if stage1_rallies else ()
        emit({"type": "progress", "task_id": task_id, "stage": "interval_union", "current": 0, "total": 1, "percent": 0.0})
        emit({"type": "progress", "task_id": task_id, "stage": "interval_union", "current": 1, "total": 1, "percent": 100.0})
        stages = [
            {
                "name": "candidate",
                "confidence_threshold": stage1_stats.confidence_threshold,
                "window_size": 3,
                "window_stride": 3,
                "retained_output": "all_window_frames",
            },
            {
                "name": "refinement",
                "confidence_threshold": config["stage2_confidence_threshold"],
                "window_size": 3,
                "window_stride": 1,
                "retained_output": "center_frame",
            },
        ]
        expansion_seconds = REFINEMENT_EXPANSION_SECONDS
        final_threshold = config["stage2_confidence_threshold"]
        if intervals:
            points, info, stats = predictor.predict_intervals(
                request["video_path"],
                intervals,
                progress_callback=progress("refinement_analysis"),
                analysis_roi=analysis_roi,
                confidence_threshold=config["stage2_confidence_threshold"],
                frame_stride=frame_stride,
            )
        else:
            points, info, stats = [], stage1_info, stage1_stats

    duration = float(info.duration or 0.0)
    pose = None
    pose_extractor = os.environ.get("TTCUT_POSE_EXTRACTOR", "").strip()
    # Pose parameters were fitted on a whole-video trajectory; two-stage analysis only has the
    # ball inside candidate windows, so it keeps the ball-only segmenter.
    if pose_extractor and net_geometry is not None and config["mode"] == "full":
        try:
            pose = extract_pose_signals(
                pose_extractor, request["video_path"], calibration, net_geometry,
                duration, progress("pose_analysis"))
        except PoseUnavailable as error:
            # Pose only adds recall; without it the ball-only segmenter still runs.
            sys.stderr.write(f"pose unavailable, segmenting on the ball alone: {error}\n")
        emit({"type": "progress", "task_id": task_id, "stage": "pose_analysis", "current": 1, "total": 1, "percent": 100.0})
    rally_params = POSE_RALLY_PARAMS if pose is not None else DEFAULT_RALLY_PARAMS

    emit({"type": "progress", "task_id": task_id, "stage": "postprocess", "current": 0, "total": 1, "percent": 0.0})
    bounce_frames = detect_blurball_bounce_frames(points, calibration)
    rallies = group_rallies(
        bounce_frames, points,
        calibration=calibration, net_geometry=net_geometry,
        params=rally_params, duration_seconds=duration, pose=pose,
    )
    points_by_frame = {point.frame: point for point in points}
    bounce_times = sorted({
        round(max(0.0, min(duration, float(point.time))) if duration else max(0.0, float(point.time)), 6)
        for frame in bounce_frames
        if (point := points_by_frame.get(frame)) is not None and math.isfinite(point.time)
    })
    normalized = []
    for index, rally in enumerate(rallies, start=1):
        start = max(0.0, float(rally.start_time))
        end = min(duration, float(rally.end_time)) if duration else float(rally.end_time)
        if not all(math.isfinite(value) for value in (start, end)) or end <= start:
            continue
        normalized.append({
            "id": f"rally_{len(normalized) + 1:03d}",
            "index": len(normalized) + 1,
            "bounce_count": rally.bounce_count,
            "start_time_seconds": round(start, 6),
            "end_time_seconds": round(end, 6),
            **({"confidence": rally.confidence} if rally.confidence is not None else {}),
            **({"serve_side": rally.serve_side} if rally.serve_side is not None else {}),
            **({"last_bounce_side": rally.last_bounce_side}
               if rally.last_bounce_side is not None else {}),
        })
    emit({"type": "progress", "task_id": task_id, "stage": "postprocess", "current": 1, "total": 1, "percent": 100.0})
    result = {
        "schema_version": 1,
        "video": {
            "path": str(info.path),
            "duration_seconds": duration,
            "width": info.width,
            "height": info.height,
            "fps": float(info.fps or 0.0),
            "variable_frame_rate": False,
            "video_codec": "unknown",
            "audio_codec": None,
            "container": info.path.suffix.lower().lstrip("."),
            "frame_count": info.source_frame_count or info.decoded_frame_count,
        },
        "rallies": normalized,
        "bounce_times_seconds": bounce_times,
        "calibration": {
            "video_width": calibration.video_width,
            "video_height": calibration.video_height,
            "points": {name: list(point) for name, point in zip(
                ("top_left", "top_right", "bottom_right", "bottom_left"), calibration.points,
            )},
        },
        "model_provenance": {
            "profile": "blurball_v1",
            "component_version": loaded.component_version,
            "roi": {
                "x": analysis_roi.x0,
                "y": analysis_roi.y0,
                "width": analysis_roi.width,
                "height": analysis_roi.height,
            },
            "main_input": {
                "width": stats.model_width,
                "height": stats.model_height,
            },
            "aux_input": None,
            "detection": {
                "confidence_threshold": final_threshold,
                "step": 1 if config["mode"] == "two_stage" else stats.step,
                "maximum_displacement_pixels": stats.maximum_displacement_pixels,
                "landing_region": "expanded_table",
                "tracking_region": "table_column",
                "frame_stride": frame_stride,
            },
            "analysis": {
                "schema_version": 2,
                "mode": config["mode"],
                **({"interval_expansion_seconds": expansion_seconds} if expansion_seconds is not None else {}),
                "stages": stages,
                # Omitted when the net line could not be resolved, which is also exactly when
                # group_rallies falls back to bounce-gap grouping -- so its absence records
                # that the older algorithm produced these rallies.
                **({"segmentation": {
                    "version": 3 if rally_params.clip_filter is not None else 2,
                    "net_axis": net_geometry.axis,
                    "net_geometry_source": net_geometry.source,
                    "min_play_seconds": rally_params.min_play_seconds,
                    "min_gap_seconds": rally_params.min_gap_seconds,
                    "lead_in_seconds": rally_params.lead_in_seconds,
                    "lead_out_seconds": rally_params.lead_out_seconds,
                    "player_pose": pose is not None,
                }} if net_geometry is not None else {}),
            },
        },
    }
    if table_analysis is None and choice["method"] == "precalibrated":
        table_analysis = choice.get("table_analysis")
    if table_analysis is not None:
        result["table_analysis"] = table_analysis
    return result


def main() -> int:
    task_id = "00000000-0000-0000-0000-000000000000"
    traceback_text = ""
    try:
        line = sys.stdin.readline()
        if not line:
            raise InvalidRequestError("No analysis request was provided.")
        request = validate_request(json.loads(line))
        task_id = request["task_id"]
        result = analyze(request)
        emit({"type": "result", "task_id": task_id, "data": result})
        return 0
    except json.JSONDecodeError as exc:
        error: Exception = InvalidRequestError("Analysis request is not valid JSON.")
        error.__cause__ = exc
        traceback_text = "".join(traceback.format_exception(error))
    except Exception as exc:  # Worker boundary converts every failure to one event.
        error = exc
        traceback_text = traceback.format_exc()
    code = error.code if isinstance(error, WorkerError) else "ANALYSIS_FAILED"
    recoverable = error.recoverable if isinstance(error, WorkerError) else True
    print(traceback_text or f"{type(error).__name__}: {error}", file=sys.stderr, flush=True)
    emit({
        "type": "error", "task_id": task_id, "code": code,
        "message": str(error) or code, "recoverable": recoverable,
    })
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
