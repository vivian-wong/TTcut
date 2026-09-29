from __future__ import annotations

import json
import stat
import sys

import numpy as np
import pytest

from ttcut_worker.calibration import TableCalibration
from ttcut_worker.pose import (
    JOINT_COUNT, LEFT_SHOULDER, LEFT_WRIST, NECK, POSE_FEATURE_NAMES, RIGHT_SHOULDER,
    RIGHT_WRIST, ROOT, PoseSignals, PoseUnavailable, assign_players, extract_pose_signals,
    parse_pose_lines, player_anchors, pose_feature_matrix, pose_signals,
)
from ttcut_worker.rallies import group_rallies
from ttcut_worker.rally_params import POSE_RALLY_PARAMS
from ttcut_worker.table_geometry import resolve_net_geometry

CALIBRATION = TableCalibration.from_points(1920, 1080, {
    "top_left": [717.0, 539.0], "top_right": [1264.0, 573.0],
    "bottom_right": [976.0, 679.0], "bottom_left": [537.0, 633.0],
})


def person(x: float, y: float, wrist_dy: float = 60.0) -> list[list[float]]:
    """A standing figure: neck at (x, y - 100), root at (x, y), wrists below the shoulders."""
    joints = [[0.0, 0.0, 0.0] for _ in range(JOINT_COUNT)]
    joints[NECK] = [x, y - 100, 0.9]
    joints[ROOT] = [x, y, 0.9]
    joints[LEFT_SHOULDER] = [x - 20, y - 90, 0.9]
    joints[RIGHT_SHOULDER] = [x + 20, y - 90, 0.9]
    joints[LEFT_WRIST] = [x - 30, y - 90 + wrist_dy, 0.9]
    joints[RIGHT_WRIST] = [x + 30, y - 90 + wrist_dy, 0.9]
    return joints


def test_players_stand_behind_the_two_ends_of_the_table():
    near, far = player_anchors(CALIBRATION, resolve_net_geometry(CALIBRATION))
    # IMG_4833: the players' hips sit around (512, 635) and (1274, 530)
    assert near[0] < 537 and far[0] > 1264


def test_the_person_at_each_end_is_the_player_and_a_passer_by_is_not():
    anchors = [(500.0, 600.0), (1300.0, 600.0)]
    spectator = person(900, 300)
    frames = [[person(510, 610), spectator, person(1290, 590)]]
    near, far = assign_players(frames, anchors, radius=200)[0]
    assert near[ROOT][:2] == [510, 610]
    assert far[ROOT][:2] == [1290, 590]
    assert assign_players([[spectator]], anchors, radius=200) == [[None, None]]


def test_a_player_is_followed_rather_than_swapped_for_whoever_is_nearest_the_end():
    anchors = [(500.0, 600.0), (1300.0, 600.0)]
    frames = [[person(560, 600)], [person(565, 600), person(505, 600)]]
    picks = assign_players(frames, anchors, radius=200)
    assert picks[1][0][ROOT][0] == 565


def test_signals_measure_wrist_speed_in_torso_lengths_per_second():
    still = person(500, 600)
    moved = [list(joint) for joint in still]
    moved[LEFT_WRIST] = [still[LEFT_WRIST][0] + 20, still[LEFT_WRIST][1], 0.9]  # 0.2 torso
    signals = pose_signals([0.0, 0.1], [[still, None], [moved, None]])
    assert np.isnan(signals.wrist_speed[0, 0])
    assert signals.wrist_speed[1, 0] == pytest.approx(2.0)
    assert signals.body_speed[1, 0] == pytest.approx(0.0)
    assert signals.present[:, 1].tolist() == [0.0, 0.0]


def test_arm_raise_is_positive_only_when_a_wrist_is_above_its_shoulder():
    lowered = pose_signals([0.0], [[person(500, 600, wrist_dy=60), None]])
    tossing = pose_signals([0.0], [[person(500, 600, wrist_dy=-50), None]])
    assert lowered.arm_raise[0, 0] < 0 < tossing.arm_raise[0, 0]


def test_speed_is_undefined_across_a_long_gap():
    signals = pose_signals([0.0, 1.0], [[person(500, 600), None], [person(560, 600), None]])
    assert np.isnan(signals.body_speed[1, 0])


def test_feature_matrix_is_finite_and_sampled_at_the_ball_times():
    times = np.arange(0.0, 3.0, 0.1)
    nan = np.full((len(times), 2), np.nan)
    signals = PoseSignals(times, nan, nan, nan, np.zeros((len(times), 2)))
    matrix = pose_feature_matrix(signals, np.arange(0.0, 3.0, 1 / 30))
    assert matrix.shape == (90, len(POSE_FEATURE_NAMES))
    assert np.isfinite(matrix).all()


def test_signals_round_trip_through_the_fixture_format(tmp_path):
    signals = pose_signals([0.0, 0.1], [[person(500, 600), None], [person(505, 600), None]])
    signals.save(tmp_path / "pose.npz")
    loaded = PoseSignals.load(tmp_path / "pose.npz")
    np.testing.assert_allclose(loaded.body_speed, signals.body_speed, rtol=1e-6)
    assert loaded.present.tolist() == signals.present.tolist()


def test_parse_skips_blank_lines_and_malformed_people():
    lines = [json.dumps({"t": 0.1, "people": [person(1, 2), [[0, 0, 0]]]}), "", ]
    times, frames = parse_pose_lines(lines)
    assert times == [0.1] and len(frames[0]) == 1


def test_pose_parameters_refuse_to_run_without_pose():
    with pytest.raises(ValueError, match="need player pose"):
        group_rallies([], [], calibration=CALIBRATION,
                      net_geometry=resolve_net_geometry(CALIBRATION), params=POSE_RALLY_PARAMS)


def _script(tmp_path, body: str):
    path = tmp_path / "extract_pose"
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_extract_runs_the_executable_and_reports_progress(tmp_path):
    frames = [{"t": t / 10, "people": [person(505, 600), person(1290, 600)]} for t in range(5)]
    body = "import json\n" + "".join(f"print(json.dumps({frame!r}))\n" for frame in frames)
    seen = []
    signals = extract_pose_signals(_script(tmp_path, body), "video.mov", CALIBRATION,
                                   resolve_net_geometry(CALIBRATION), 1.0,
                                   lambda current, total: seen.append((current, total)))
    assert len(signals.time) == 5
    assert signals.present.sum(axis=0).tolist() == [5.0, 5.0]
    assert seen and seen[-1][1] == 1


def test_extract_failures_are_reported_as_pose_unavailable(tmp_path):
    geometry = resolve_net_geometry(CALIBRATION)
    with pytest.raises(PoseUnavailable, match="not found"):
        extract_pose_signals(tmp_path / "missing", "video.mov", CALIBRATION, geometry)
    failing = _script(tmp_path, "import sys\nsys.stderr.write('no video track')\nsys.exit(1)\n")
    with pytest.raises(PoseUnavailable, match="no video track"):
        extract_pose_signals(failing, "video.mov", CALIBRATION, geometry)
    garbage = _script(tmp_path, "print('not json')\n")
    with pytest.raises(PoseUnavailable, match="malformed"):
        extract_pose_signals(garbage, "video.mov", CALIBRATION, geometry)
