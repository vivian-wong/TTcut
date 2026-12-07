# New labeled match: 2884946751

Source: `2884946751-852895846-c65a2d31-ea65-4de2-b08d-b5c1639d9ae8 - rallies`
in Downloads. The XML supplies 57 source-time rally intervals. Compact labels,
ball trajectory, calibration metadata, and pose signals are saved as
`worker/tests/fixtures/rally/match6.*`. The normalized labels contain the XML hash.

The saved application analysis (segmentation v3) has 87 clips, two missed labels,
30 extra clips, and frame IoU 0.7140. Fresh cached inference reproduces this closely:
two misses, 29 extras, IoU 0.7132 (the exact value is in the local comparison report).
These are baseline results, not an accuracy improvement from this change.

## Offline calibration correction

This camera's projected table edges make the aspect heuristic choose a width-axis
net. The application recovered a length-axis net from the table model. Previously,
`pose_signals.py` and `eval_match.py` discarded that recovery metadata, so their
measurements diverged from the real application. The incorrect geometry found the
far player's pose in only 14.8% of samples; the saved geometry yields 80.2%.

The trajectory cache now retains supplied `table_analysis` metadata. Pose reduction,
frame fitting, and evaluation pass it to the same net resolver as the application.
Existing caches without metadata keep their previous aspect fallback. The new
fixture and regression test preserve this camera's recovery metadata.

## Candidate refit

A four-video clip-filter refit, using the original three training fixtures plus
this new match, keeps two misses and reduces new-match extras to 25. However, it
raises extras on IMG_4833 from nine to ten and lowers frame IoU from 0.8032 to
0.7998, below the existing 0.80 pose accuracy gate. Partial blends also produce
mixed results on other matches. The runtime parameters and original training
manifest therefore remain unchanged.

Local experiment files are in `artifacts/match6`: `evaluation.json` is the saved
application comparison, `candidate-fit.json` records fitting and blocked validation,
and `blend-0.json` through `blend-1.json` record comparisons to the current model.
The manifest in `training.json` reproduces the candidate with:

```sh
.venv/bin/python scripts/fit_clip_filter.py \
  --manifest artifacts/match6/training.json \
  --check-manifest artifacts/match5/check-matches.json \
  --out artifacts/match6/candidate-fit.json
```

The new fixture is a development regression case, not an untouched benchmark:
it has now been examined and used in rejected fitting experiments.
