"""Adapters for the rally-interval shapes that exist in this repo."""
from __future__ import annotations

import hashlib
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

# (start_key, end_key), most specific first
INTERVAL_KEYS = (
    ("rally_start_seconds", "rally_end_seconds"),   # GT + the ttcut clip manifest
    ("start_time_seconds", "end_time_seconds"),     # worker AnalysisResultV1
    ("source_start_seconds", "source_end_seconds"),  # betterplay_segments.json
    ("start_seconds", "end_seconds"),
)

RALLY_LIST_KEYS = ("rallies", "clips", "segments")


def sha256(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rally_list(payload) -> list[dict]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), dict):   # a raw worker NDJSON result envelope
            payload = payload["data"]
        for key in RALLY_LIST_KEYS:
            if isinstance(payload.get(key), list):
                return payload[key]
    raise ValueError("no rally list found; expected one of " + ", ".join(RALLY_LIST_KEYS))


def load_intervals(path: Path) -> tuple[list[tuple[float, float]], dict]:
    """Rally intervals plus whatever metadata the file carries (duration, fps)."""
    if Path(path).suffix.lower() == ".xml":
        return load_xml_intervals(path)
    payload = json.loads(Path(path).read_text())
    rallies = _rally_list(payload)
    if not rallies:
        return [], {}
    for start_key, end_key in INTERVAL_KEYS:
        if start_key in rallies[0] and end_key in rallies[0]:
            intervals = [(float(r[start_key]), float(r[end_key])) for r in rallies]
            break
    else:
        raise ValueError(
            f"unrecognised rally shape; keys were {sorted(rallies[0])}"
        )
    intervals.sort()
    meta = {}
    if isinstance(payload, dict):
        for key in ("source_duration_seconds", "duration_seconds", "source_fps", "source", "cut"):
            if key in payload:
                meta[key] = payload[key]
        video = payload.get("video")
        if isinstance(video, dict):
            meta.setdefault("source_duration_seconds", video.get("duration_seconds"))
            meta.setdefault("source_fps", video.get("fps"))
    return intervals, meta


def load_xml_intervals(path: Path) -> tuple[list[tuple[float, float]], dict]:
    """Read source in/out points from a single-source FCP7 rally export.

    Timeline start/end describe the joined cut, not the original footage. Audio
    clipitems duplicate video labels and must never become additional rallies.
    """
    root = ET.parse(path).getroot()
    sequence = root.find("sequence")
    if root.tag != "xmeml" or sequence is None:
        raise ValueError("expected an FCP7 xmeml sequence")
    files = {f.get("id"): f for f in sequence.findall(".//file")
             if f.find("pathurl") is not None}
    intervals, sources = [], set()
    meta = {"annotation_sha256": sha256(Path(path))}
    for clip in sequence.findall("media/video/track/clipitem"):
        reference = clip.find("file")
        source = files.get(reference.get("id")) if reference is not None else None
        if source is None:
            raise ValueError("video clip has no resolved source file")
        sources.add(source.findtext("pathurl"))
        if len(sources) > 1:
            raise ValueError("rally evaluation requires one source video")
        if clip.find("filter") is not None:
            raise ValueError("filtered or retimed clips are not supported as rally labels")
        rate = source.find("rate")
        if rate is None:
            rate = clip.find("rate")
        if rate is None:
            rate = sequence.find("rate")
        fps = float(rate.findtext("timebase")) if rate is not None else 0.0
        if rate is not None and rate.findtext("ntsc", "FALSE").upper() == "TRUE":
            fps *= 1000 / 1001
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("invalid XML source frame rate")
        start, end = int(clip.findtext("in")), int(clip.findtext("out"))
        duration = int(source.findtext("duration"))
        if not 0 <= start < end <= duration:
            raise ValueError("XML source in/out points are outside the video")
        intervals.append((start / fps, end / fps))
        meta.update(source=source.findtext("pathurl"), source_fps=fps,
                    source_duration_seconds=duration / fps)
    if not intervals:
        raise ValueError("XML contains no video rally clips")
    intervals.sort()
    if any(a[1] > b[0] for a, b in zip(intervals, intervals[1:])):
        raise ValueError("XML rally labels overlap in source time")
    return intervals, meta
