"""Adapters for the rally-interval shapes that exist in this repo."""
from __future__ import annotations

import hashlib
import json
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
