from __future__ import annotations

import numpy as np
import pytest

from ttcut_worker.rally_params import MIN_OUTPUT_GAP_SECONDS, MAX_MIN_GAP_SECONDS, RallyParams
from ttcut_worker.rally_segmenter import _runs, pad, repair, viterbi

FPS = 30.0


def test_viterbi_follows_an_unambiguous_signal():
    assert viterbi(np.full(50, 3.0), 4.0, 4.0).all()
    assert not viterbi(np.full(50, -3.0), 4.0, 4.0).any()


def test_viterbi_does_not_split_a_rally_that_dips_in_the_middle():
    logit = np.full(120, 2.0)
    logit[58:62] = -2.0     # four frames of lost ball mid-rally
    # Leaving and re-entering costs more than riding out the dip.
    states = viterbi(logit, enter_penalty=8.0, exit_penalty=8.0)
    assert states.all()


def test_viterbi_does_split_when_the_idle_stretch_outweighs_the_penalty():
    logit = np.full(200, 2.0)
    logit[80:140] = -2.0
    states = viterbi(logit, enter_penalty=8.0, exit_penalty=8.0)
    assert len(_runs(states)) == 2


def test_viterbi_handles_an_empty_track():
    assert len(viterbi(np.zeros(0), 1.0, 1.0)) == 0


def test_repair_fills_a_short_dropout_then_drops_a_short_burst():
    states = np.zeros(300, dtype=bool)
    states[30:120] = True          # a 3s rally ...
    states[70:75] = False          # ... with a 0.17s hole
    states[200:210] = True         # and a 0.33s burst of noise
    repaired = repair(states, FPS, min_play_seconds=1.5, min_gap_seconds=0.4)
    assert repaired[30:120].all()          # the hole was filled
    assert not repaired[200:210].any()     # the burst was dropped
    assert _runs(repaired) == [(30, 120)]


def test_repair_does_not_bridge_a_gap_at_the_ends_of_the_track():
    states = np.zeros(100, dtype=bool)
    states[5:100] = True
    repaired = repair(states, FPS, min_play_seconds=0.0, min_gap_seconds=0.4)
    assert not repaired[:5].any()


def test_padding_clamps_to_the_video():
    padded = pad([(0.2, 5.0)], lead_in=1.0, lead_out=1.0, duration_seconds=5.5)
    assert padded == [(0.0, 5.5)]


def test_padding_never_closes_a_short_gap_between_two_rallies():
    # The ground truth's tightest pair is 0.48s apart; padding must not fuse it.
    detected = [(10.0, 14.0), (14.48, 19.0)]
    padded = pad(detected, lead_in=1.5, lead_out=1.0, duration_seconds=60.0)
    assert len(padded) == 2
    gap = padded[1][0] - padded[0][1]
    assert gap == pytest.approx(MIN_OUTPUT_GAP_SECONDS)
    # and the split sits at the midpoint of the original gap
    assert padded[0][1] == pytest.approx(14.24 - MIN_OUTPUT_GAP_SECONDS / 2)


def test_padding_leaves_well_separated_rallies_alone():
    padded = pad([(10.0, 14.0), (30.0, 34.0)], lead_in=1.5, lead_out=1.0,
                 duration_seconds=60.0)
    assert padded == [(8.5, 15.0), (28.5, 35.0)]


def test_params_reject_a_min_gap_that_would_fuse_real_rallies():
    kwargs = dict(
        feature_mean=(0.0,) * 6, feature_scale=(1.0,) * 6, weights=(1.0,) * 6,
        intercept=0.0, enter_penalty=1.0, exit_penalty=1.0,
        min_play_seconds=1.0, lead_in_seconds=0.0, lead_out_seconds=0.0,
    )
    RallyParams(min_gap_seconds=MAX_MIN_GAP_SECONDS, **kwargs)
    with pytest.raises(ValueError, match="0.48s"):
        RallyParams(min_gap_seconds=0.5, **kwargs)
