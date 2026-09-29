"""Player body pose as a rally signal.

The ball detector alone misses points it cannot see: a rally where the near player's body
hides the ball for most of the point, or a serve that is tossed and never struck, which puts
no ball on the table at all. Both players moving hard at the same time is visible regardless,
and it is equally informative the other way -- a ball knocked back to the server between
points crosses the net like play, but only one player moves.

Pose comes from Apple Vision (``native/pose/extract_pose.swift``), run as a separate
executable so the worker needs no extra Python dependency. When the executable is missing or
fails, analysis carries on with the ball-only segmenter.
"""
from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import numpy as np

from .calibration import TABLE_LENGTH_CM, TABLE_WIDTH_CM, TableCalibration
from .table_geometry import NetGeometry

POSE_SAMPLE_FPS = 10.0
# Joint indices, in the order extract_pose.swift writes them.
NECK, LEFT_SHOULDER, RIGHT_SHOULDER = 5, 6, 7
LEFT_WRIST, RIGHT_WRIST, ROOT = 10, 11, 12
JOINT_COUNT = 19
MIN_JOINT_CONFIDENCE = 0.2
# Where a player stands: this far behind the end line, on the table's centre line.
PLAYER_STANDOFF_CM = 80.0
# A person further than this from a player's standing spot is a spectator or someone at the
# next table. As a fraction of frame width; 0.22 is ~420 px at 1080p.
PLAYER_RADIUS_FRACTION = 0.22
# Speeds are only defined between pose samples this close together.
MAX_SPEED_GAP_SECONDS = 0.35
# A torso shorter than this many pixels is a detection too small to measure speed from.
MIN_TORSO_PIXELS = 5.0
POSE_WINDOW_SECONDS = 1.0

POSE_FEATURE_NAMES = (
    "both_wrist_speed", "max_wrist_speed", "both_body_speed", "max_arm_raise", "both_present",
)

Person = Sequence[Sequence[float]]      # JOINT_COUNT x (x, y, confidence), pixels


class PoseUnavailable(RuntimeError):
    """Pose could not be extracted; the caller falls back to ball-only segmentation."""


@dataclass(frozen=True)
class PoseSignals:
    """Per pose sample, per player (column 0 and 1, one per table end)."""
    time: np.ndarray            # (n,)
    wrist_speed: np.ndarray     # (n, 2) torso lengths per second, NaN where unknown
    body_speed: np.ndarray      # (n, 2)
    arm_raise: np.ndarray       # (n, 2) highest wrist above its shoulder, in torso lengths
    present: np.ndarray         # (n, 2) 1.0 if the player was found, else 0.0

    def save(self, path: Path) -> None:
        single = {name: getattr(self, name).astype(np.float32)
                  for name in ("wrist_speed", "body_speed", "arm_raise")}
        np.savez_compressed(path, time=self.time, present=self.present.astype(np.uint8), **single)

    @classmethod
    def load(cls, path: Path) -> "PoseSignals":
        data = np.load(path)
        return cls(*(data[name].astype(np.float64) for name in
                     ("time", "wrist_speed", "body_speed", "arm_raise", "present")))


def player_anchors(calibration: TableCalibration,
                   net_geometry: NetGeometry) -> tuple[tuple[float, float], tuple[float, float]]:
    """Image positions where the two players stand, one behind each end of the table."""
    if net_geometry.axis == "length":
        spots = ((-PLAYER_STANDOFF_CM, TABLE_WIDTH_CM / 2),
                 (TABLE_LENGTH_CM + PLAYER_STANDOFF_CM, TABLE_WIDTH_CM / 2))
    else:
        spots = ((TABLE_LENGTH_CM / 2, -PLAYER_STANDOFF_CM),
                 (TABLE_LENGTH_CM / 2, TABLE_WIDTH_CM + PLAYER_STANDOFF_CM))
    first, second = (calibration.table_to_image(x, y) for x, y in spots)
    return first, second


def _joint(person: Person, index: int) -> tuple[float, float] | None:
    x, y, confidence = person[index]
    return (float(x), float(y)) if confidence >= MIN_JOINT_CONFIDENCE else None


def _centre(person: Person) -> tuple[float, float] | None:
    return _joint(person, ROOT) or _joint(person, NECK)


def assign_players(frames: Iterable[Sequence[Person]],
                   anchors: Sequence[tuple[float, float]],
                   radius: float) -> list[list[Person | None]]:
    """Pick, per frame, the person standing at each end.

    Each player is followed from where they were last seen, so someone walking past the end
    does not steal the slot, but only within `radius` of the end itself.
    """
    chosen: list[list[Person | None]] = []
    previous: list[tuple[float, float] | None] = [None, None]
    for people in frames:
        centred = [(centre, person) for person in people if (centre := _centre(person))]
        picks: list[Person | None] = [None, None]
        for side, end in enumerate(anchors):
            reference = previous[side] or end
            best = None
            for centre, person in centred:
                if math.dist(centre, end) > radius:
                    continue
                distance = math.dist(centre, reference)
                if best is None or distance < best[0]:
                    best = (distance, person, centre)
            picks[side] = best[1] if best else None
            previous[side] = best[2] if best else None
        chosen.append(picks)
    return chosen


def pose_signals(times: Sequence[float], players: Sequence[Sequence[Person | None]]) -> PoseSignals:
    count = len(times)
    wrist_speed = np.full((count, 2), np.nan)
    body_speed = np.full((count, 2), np.nan)
    arm_raise = np.full((count, 2), np.nan)
    present = np.zeros((count, 2))
    previous: list[tuple | None] = [None, None]
    for index, picks in enumerate(players):
        for side, person in enumerate(picks):
            if person is None:
                previous[side] = None
                continue
            present[index, side] = 1.0
            neck, root = _joint(person, NECK), _joint(person, ROOT)
            torso = math.dist(neck, root) if neck and root else math.nan
            if not torso >= MIN_TORSO_PIXELS:
                previous[side] = None
                continue
            wrists = (_joint(person, LEFT_WRIST), _joint(person, RIGHT_WRIST))
            shoulders = (_joint(person, LEFT_SHOULDER), _joint(person, RIGHT_SHOULDER))
            raises = [shoulder[1] - wrist[1] for wrist, shoulder in zip(wrists, shoulders)
                      if wrist and shoulder]
            if raises:
                arm_raise[index, side] = max(raises) / torso
            centre = _centre(person)
            if previous[side] is not None:
                last_time, last_centre, last_wrists = previous[side]
                step = float(times[index]) - last_time
                if 0 < step < MAX_SPEED_GAP_SECONDS:
                    speeds = [math.dist(now, before) / step / torso
                              for now, before in zip(wrists, last_wrists) if now and before]
                    if speeds:
                        wrist_speed[index, side] = max(speeds)
                    if centre and last_centre:
                        body_speed[index, side] = math.dist(centre, last_centre) / step / torso
            previous[side] = (float(times[index]), centre, wrists)
    return PoseSignals(np.asarray(times, dtype=np.float64), wrist_speed, body_speed,
                       arm_raise, present)


def _window_mean(values: np.ndarray, half: int) -> np.ndarray:
    """Centred mean over finite values; 0 where a window has none."""
    finite = np.isfinite(values)
    total = np.concatenate([[0.0], np.cumsum(np.where(finite, values, 0.0))])
    counted = np.concatenate([[0], np.cumsum(finite)])
    index = np.arange(len(values))
    low = np.clip(index - half, 0, len(values))
    high = np.clip(index + half + 1, 0, len(values))
    number = counted[high] - counted[low]
    return np.where(number > 0, (total[high] - total[low]) / np.maximum(number, 1), 0.0)


def pose_feature_matrix(signals: PoseSignals, times: np.ndarray) -> np.ndarray:
    """POSE_FEATURE_NAMES columns, sampled at the ball-analysis `times`."""
    if len(signals.time) == 0:
        return np.zeros((len(times), len(POSE_FEATURE_NAMES)))
    intervals = np.diff(signals.time)
    positive = intervals[intervals > 0]
    fps = 1.0 / float(np.median(positive)) if positive.size else POSE_SAMPLE_FPS
    half = max(1, int(round(POSE_WINDOW_SECONDS * fps / 2)))

    def smoothed(values: np.ndarray) -> np.ndarray:
        return np.column_stack([_window_mean(values[:, side], half) for side in (0, 1)])

    wrist, body = smoothed(signals.wrist_speed), smoothed(signals.body_speed)
    per_sample = np.column_stack([
        np.log1p(wrist.min(axis=1)),
        np.log1p(wrist.max(axis=1)),
        np.log1p(body.min(axis=1)),
        smoothed(signals.arm_raise).max(axis=1),
        smoothed(signals.present).min(axis=1),
    ])
    nearest = np.clip(np.searchsorted(signals.time, times), 0, len(signals.time) - 1)
    return per_sample[nearest]


def parse_pose_lines(lines: Iterable[str]) -> tuple[list[float], list[list[Person]]]:
    times: list[float] = []
    frames: list[list[Person]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        record = json.loads(line)
        people = [person for person in record.get("people", [])
                  if len(person) == JOINT_COUNT]
        times.append(float(record["t"]))
        frames.append(people)
    return times, frames


def extract_pose_signals(executable: str | Path, video_path: str | Path,
                         calibration: TableCalibration, net_geometry: NetGeometry,
                         duration_seconds: float | None = None,
                         progress: Callable[[int, int], None] | None = None) -> PoseSignals:
    """Run the pose executable over the video and reduce it to per-player signals."""
    executable = Path(executable)
    if not executable.is_file():
        raise PoseUnavailable(f"pose extractor not found: {executable}")
    try:
        process = subprocess.Popen(
            [str(executable), str(video_path), f"{POSE_SAMPLE_FPS:g}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as error:
        raise PoseUnavailable(f"pose extractor could not start: {error}") from error

    total = max(1, int(duration_seconds or 0))

    def lines():
        assert process.stdout is not None
        for line in process.stdout:
            if progress and duration_seconds:
                try:
                    progress(min(total, int(json.loads(line)["t"])), total)
                except (ValueError, KeyError):
                    pass
            yield line

    try:
        times, frames = parse_pose_lines(lines())
    except (ValueError, KeyError) as error:
        process.kill()
        raise PoseUnavailable(f"pose extractor wrote malformed output: {error}") from error
    stderr = process.stderr.read() if process.stderr else ""
    if process.wait() != 0:
        raise PoseUnavailable(f"pose extractor failed: {stderr.strip()[-500:]}")
    if not times:
        raise PoseUnavailable("pose extractor produced no frames")
    radius = PLAYER_RADIUS_FRACTION * calibration.video_width
    players = assign_players(frames, player_anchors(calibration, net_geometry), radius)
    return pose_signals(times, players)
