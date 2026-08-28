from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from pongcut.analysis import AnalysisResult, analyze
from pongcut.export import export_segments
from pongcut.metadata import write_metadata
from pongcut.segments import (
    FINAL_RALLY_TAIL_SECONDS,
    build_segments,
)
from ttcut_worker.video import validate_video_path


ProgressCallback = Callable[[str, int, int], None]


@dataclass(frozen=True)
class RunResult:
    """Paths and analysis information produced by one TTcut run."""

    source: Path
    output: Path
    metadata: Path
    analysis: AnalysisResult
    segment_count: int


def _paired_output_paths(source: Path) -> tuple[Path, Path]:
    """Return the first unused MP4/JSON pair beside the source video."""

    for index in range(1, 10_000):
        suffix = "_ttcut" if index == 1 else f"_ttcut_{index}"
        output = source.with_name(f"{source.stem}{suffix}.mp4")
        metadata = source.with_name(f"{source.stem}{suffix}.json")
        if not output.exists() and not metadata.exists():
            return output, metadata
    raise RuntimeError("Could not find an unused TTcut output name.")


def run(
    video_value: str | Path,
    *,
    mode: str = "highlights",
    threshold: int = 5,
    pre_roll_seconds: float = 2.5,
    post_roll_seconds: float = 1.0,
    device: str = "auto",
    progress_callback: ProgressCallback | None = None,
) -> RunResult:
    """Analyze one MP4/MOV and export TTcut's selected rally groups."""

    if mode not in {"all", "highlights"}:
        raise ValueError("Mode must be all or highlights.")
    if mode == "highlights" and threshold not in {3, 5, 7}:
        raise ValueError("Highlight threshold must be 3, 5, or 7.")

    source = validate_video_path(video_value)

    def report(stage: str, current: int, total: int) -> None:
        if progress_callback is not None:
            progress_callback(stage, current, total)

    analysis = analyze(source, device=device, progress_callback=report)
    report("preparing", 0, 1)
    segments = build_segments(
        analysis.rallies,
        threshold if mode == "highlights" else None,
        analysis.duration,
        pre_roll_seconds=pre_roll_seconds,
        post_roll_seconds=post_roll_seconds,
        mode=mode,
        final_rally_tail_seconds=FINAL_RALLY_TAIL_SECONDS,
    )
    output, metadata = _paired_output_paths(source)
    report("exporting", 0, 1)
    exported = export_segments(
        source,
        segments,
        threshold if mode == "highlights" else 1,
        fps=analysis.fps,
        output_path=output,
    )
    written_metadata = write_metadata(
        source,
        analysis.rallies,
        threshold if mode == "highlights" else 1,
        analysis.duration,
        output_path=metadata,
        pre_roll_seconds=pre_roll_seconds,
        post_roll_seconds=post_roll_seconds,
        mode=mode,
        final_rally_tail_seconds=FINAL_RALLY_TAIL_SECONDS,
        device=analysis.device,
    )
    report("complete", 1, 1)
    return RunResult(
        source=source,
        output=exported,
        metadata=written_metadata,
        analysis=analysis,
        segment_count=len(segments),
    )

