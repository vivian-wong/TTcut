"""The worker's fixed vocabularies must match the renderer's zod contracts.

Widening automatic calibration from five samples to nine silently broke
`calibrationResultSchema`, so the main process rejected every automatic
calibration with INVALID_WORKER_OUTPUT. These tests fail on that drift instead.
"""
from __future__ import annotations

import re
from pathlib import Path

from ttcut_worker.table_analyze import KEYPOINT_LABELS, SAMPLE_LABELS, SAMPLE_RATIOS

CONTRACTS = Path(__file__).parents[2] / "src" / "shared" / "contracts.ts"


def string_array(name: str) -> list[str]:
    source = CONTRACTS.read_text(encoding="utf-8")
    # The lookbehind keeps TABLE_SAMPLE_LABELS from matching inside LEGACY_TABLE_SAMPLE_LABELS.
    match = re.search(rf"(?<![A-Z_]){name}\s*=\s*\[(.*?)\]\s*as const", source, re.DOTALL)
    assert match, f"{name} not found in {CONTRACTS.name}"
    return re.findall(r"'([^']+)'", match.group(1))


def test_sample_labels_match_the_renderer_contract():
    assert list(SAMPLE_LABELS) == string_array("TABLE_SAMPLE_LABELS")


def test_legacy_sample_labels_remain_parseable():
    legacy = string_array("LEGACY_TABLE_SAMPLE_LABELS")
    # Old history records must still validate, so every legacy label has to
    # survive in the current vocabulary.
    assert set(legacy) <= set(SAMPLE_LABELS)


def test_sample_ratios_and_labels_stay_the_same_length():
    assert len(SAMPLE_RATIOS) == len(SAMPLE_LABELS)
    assert SAMPLE_RATIOS[0] == 0.0 and SAMPLE_RATIOS[-1] == 1.0
    assert list(SAMPLE_RATIOS) == sorted(SAMPLE_RATIOS)


def test_keypoint_labels_match_the_renderer_contract():
    source = CONTRACTS.read_text(encoding="utf-8")
    match = re.search(r"tableKeypointLabelSchema = z\.enum\(\[(.*?)\]\)", source, re.DOTALL)
    assert match
    assert list(KEYPOINT_LABELS) == re.findall(r"'([^']+)'", match.group(1))


def test_valid_candidate_count_ceiling_covers_every_sample():
    source = CONTRACTS.read_text(encoding="utf-8")
    assert "min(2).max(TABLE_SAMPLE_LABELS.length)" in source, (
        "a valid keypoint can be confirmed by as many samples as are taken"
    )


def test_segmentation_provenance_fields_exist_in_the_contract():
    # model_provenance.analysis is .strict(), so a field the worker emits but the schema does
    # not declare is rejected wholesale as INVALID_WORKER_OUTPUT.
    source = CONTRACTS.read_text(encoding="utf-8")
    assert "segmentation: z.object({" in source
    for field in ("net_axis", "net_geometry_source", "min_play_seconds",
                  "min_gap_seconds", "lead_in_seconds", "lead_out_seconds", "player_pose"):
        assert f"{field}:" in source, f"{field} missing from {CONTRACTS.name}"


def test_net_axis_and_source_vocabularies_match_the_contract():
    from ttcut_worker.table_geometry import NetGeometry  # noqa: F401
    import typing

    from ttcut_worker import table_geometry

    source = CONTRACTS.read_text(encoding="utf-8")
    axes = set(typing.get_args(table_geometry.NetAxis))
    sources = set(typing.get_args(table_geometry.NetSource))
    assert axes == set(re.findall(r"net_axis: z\.enum\(\[([^\]]+)\]", source)[0].replace("'", "").replace(" ", "").split(","))
    assert sources == set(re.findall(r"net_geometry_source: z\.enum\(\[([^\]]+)\]", source)[0].replace("'", "").replace(" ", "").split(","))
