from dataclasses import asdict, replace

import numpy as np
import pytest

from fit_clip_filter import fit, load_match, score
from ttcut_worker.rally_features import FEATURE_NAMES, RallyFeatures
from ttcut_worker.rally_params import BASE_POSE_RALLY_PARAMS, ClipFilterParams, POSE_RALLY_PARAMS, RallyParams
from ttcut_worker.rally_segmenter import clip_features, segment

FIXTURES = 'worker/tests/fixtures/rally'


def test_clip_features_exclude_padding_and_keep_duration_separate():
    matrix = np.zeros((10, 6))
    matrix[3:5] = 2
    matrix[0:3] = 100  # unrelated motion before the play
    features = RallyFeatures(np.arange(10.), matrix, 1.)
    actual = clip_features(features, [(3., 5.)], FEATURE_NAMES)
    assert actual.shape == (1, 7)
    assert actual[0] == pytest.approx([np.log1p(2), *([2] * 6)])
    assert clip_features(features, [], FEATURE_NAMES).shape == (0, 7)


def test_filter_parameters_roundtrip_in_evaluation_json():
    assert RallyParams.from_dict(asdict(POSE_RALLY_PARAMS)) == POSE_RALLY_PARAMS
    assert RallyParams.from_dict(asdict(BASE_POSE_RALLY_PARAMS)) == BASE_POSE_RALLY_PARAMS


@pytest.mark.parametrize('scale', [(0.,), (-1.,), (float('nan'),)])
def test_filter_rejects_invalid_scales(scale):
    with pytest.raises(ValueError):
        ClipFilterParams((0.,), scale, (1.,), 0., 0.)


def test_fit_requires_positive_and_negative_examples():
    with pytest.raises(ValueError, match='both real and rejected'):
        fit(np.ones((3, 2)), np.ones(3, dtype=bool))


@pytest.fixture(scope='module', params=[('IMG_4833', 0, 9), ('match5', 0, 11), ('match4', 5, 10)])
def labeled_match(request):
    name, misses, extra = request.param
    match = load_match(dict(name=name, cache=f'{FIXTURES}/{name}.meta.json',
                           gt=f'{FIXTURES}/{name}.gt.json', pose=f'{FIXTURES}/{name}.pose.npz'))
    return match, misses, extra


def test_labeled_clips_reduce_extras_without_increasing_misses(labeled_match):
    match, misses, extra = labeled_match
    baseline = score(segment(match.features, BASE_POSE_RALLY_PARAMS, match.duration), match)
    current = score(segment(match.features, POSE_RALLY_PARAMS, match.duration), match)
    assert current['misses'] <= misses <= baseline['misses']
    assert current['false_positives'] <= extra < baseline['false_positives']
    assert current['iou'] >= baseline['iou']


def test_rejected_clips_do_not_reappear_via_bounce_fallback(monkeypatch):
    import ttcut_worker.rallies as module
    from ttcut_worker.table_geometry import LENGTH_NET
    model = replace(POSE_RALLY_PARAMS.clip_filter, threshold=1e6)
    monkeypatch.setattr(module, '_group_by_features', lambda *args: ())
    monkeypatch.setattr(module, '_group_by_bounce_gap', lambda *args: pytest.fail('reintroduced rejected clips'))
    assert module.group_rallies([1, 2], [], calibration=object(), net_geometry=LENGTH_NET,
                               pose=object(), params=replace(POSE_RALLY_PARAMS, clip_filter=model)) == ()


def test_recovery_adds_short_point_without_splitting_existing_play(monkeypatch):
    import ttcut_worker.rally_segmenter as module
    from ttcut_worker.rally_params import DEFAULT_RALLY_PARAMS
    features = RallyFeatures(np.arange(450) / 30, np.zeros((450, 6)), 30.)
    odds = np.full(450, -4.)
    odds[30:180] = 3.
    odds[90:92] = -15.  # main pass bridges this, sensitive pass splits it
    odds[310:328] = 1.  # short point, insufficient evidence for the main pass
    monkeypatch.setattr(module, 'logits', lambda *_: odds)
    params = replace(DEFAULT_RALLY_PARAMS, exit_penalty=32, min_play_seconds=1,
                     lead_in_seconds=0, lead_out_seconds=0,
                     recovery_exit_penalty=16, recovery_min_play_seconds=.5)
    clips = module.segment(features, params, 15.)
    np.testing.assert_allclose(clips, [(1., 6.), (310 / 30, 328 / 30)])


def test_new_match_retains_recovered_net_direction_in_offline_evaluation():
    # Its aspect ratio suggests width, but the app recovered a length-axis net.
    # Dropping that metadata assigns the far slot to a background player and
    # raises misses from two to six on the same cached ball trajectory.
    match = load_match(dict(name='match6', cache=f'{FIXTURES}/match6.meta.json',
                           gt=f'{FIXTURES}/match6.gt.json', pose=f'{FIXTURES}/match6.pose.npz'))
    current = score(segment(match.features, POSE_RALLY_PARAMS, match.duration), match)
    assert current['rallies'] == 57
    assert current['misses'] <= 2
    assert current['false_positives'] <= 29
    assert current['iou'] >= .71
