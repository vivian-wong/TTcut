# Auto-clipping calibration — 2026-10-02

The new labels are the 52 source-time intervals in
`2885509310-852895846-7927fa46-cee7-40cd-9d5f-a2dac0ab661d - rallies/*.xml`.
The video is 819.725 seconds, 1280×720, nominally 30 fps. XML in/out frames
use 30 fps; timeline start/end and duplicate audio clips are not labels.
The normalized fixture retains the XML SHA-256. The source XML is unchanged.

Vivian identified ball returns and activity on neighboring tables as common causes
of extra detections. The labels identify keep/drop intervals, not separate cause
classes, so the evaluation measures total extra clips rather than claiming a
per-cause success rate.

## Change

The ball and frame-level pose networks and their weights are unchanged. The pose
segmenter now scores whole candidate clips with a small logistic model using
log-duration and the mean of the existing 11 ball/pose features, measured over
unpadded play. Labels provide both real rallies and rejected activity. No minimum
bounce count is imposed, so a short failed serve can still survive.

The original temporal pass retains its long-rally boundaries. A second, more
sensitive temporal decode adds only non-overlapping candidates (exit penalty 16,
minimum play 0.5 seconds). This reuses cached features; it does not decode the
video or run the ball network again. The clip model filters the combined candidates
before export. Padding remains 2 seconds before and 1.5 seconds after. Explicitly
rejected clips cannot reappear through the bounce-only fallback.

The model uses L2=1 and a conservative log-odds threshold of -1. Training sources
are IMG_4833 (107 BetterPlay intervals), the new match (52 human labels), and the
previous user review in match4 (80 labels). Ball-only analysis retains its previous
behavior. Segmentation provenance is version 3 for the new pose path; the app
accepts both versions 2 and 3 so old history remains readable.

## Measured results

These are cached trajectories evaluated through the updated segmentation code.
The new trajectory was freshly extracted using the production BlurBall pipeline,
Apple MPS, the saved app calibration, and Apple Vision pose at 10 Hz. Minor timing
quantization makes this baseline IoU 0.7721 versus 0.7741 in the saved app result;
both have the same two misses and 18 extras.

| Match | Labels | Missed before → after | Extra clips before → after | Frame IoU before → after |
|---|---:|---:|---:|---:|
| New XML / match5 | 52 | 2 → 0 | 18 → 11 | 0.7721 → 0.8351 |
| IMG_4833 | 107 | 0 → 0 | 10 → 9 | 0.8009 → 0.8032 |
| Previous user review / match4 | 80 | 6 → 5 | 13 → 10 | 0.6752 → 0.6914 |
| Match2, excluded from fitting | 109 | 0 → 0 | 11 → 8 | 0.7256 → 0.7355 |
| Match3, excluded from fitting | 63 | 0 → 0 | 5 → 4 | 0.7768 → 0.7877 |

A miss means no predicted interval overlaps a label by more than 0.2 seconds.
All 52 new labels also receive a one-to-one match at temporal IoU ≥0.5 (previously
50). The updated output contains 66 clips versus 69. Three labeled rallies overlap
multiple predictions, versus one before; splitting remains a tradeoff. On match2
and match3, matches at temporal IoU ≥0.5 decrease by one each, despite higher
frame IoU and unchanged missing-rally counts. No metric alone proves every cut
is better.

Five contiguous held-out blocks per training video, with a five-second training
exclusion band around each block, give these additional clip-filter results:

| Match | Missed | Extra clips | Frame IoU |
|---|---:|---:|---:|
| New XML / match5 | 1 | 12 | 0.8190 |
| IMG_4833 | 1 | 8 | 0.8026 |
| Previous user review / match4 | 6 | 11 | 0.6870 |

These are **development cross-validation** results: the frame classifier is frozen,
and these videos were inspected during parameter selection. They are not an
untouched test-set estimate. The new-video training result is optimistic; one
original-video rally is lost in cross-validation. A fresh labeled match remains
the best next generalization test.

## Reproduction

From the repository root, with the existing Python environment:

```sh
.venv/bin/python scripts/fit_clip_filter.py \
  --manifest worker/tests/fixtures/rally/clip-filter-training.json \
  --out artifacts/match5/clip-filter-fit.json

.venv/bin/python scripts/eval_match.py \
  --cache worker/tests/fixtures/rally/match5.meta.json \
  --gt '2885509310-852895846-7927fa46-cee7-40cd-9d5f-a2dac0ab661d - rallies/2885509310-852895846-7927fa46-cee7-40cd-9d5f-a2dac0ab661d - rallies.xml' \
  --pose worker/tests/fixtures/rally/match5.pose.npz \
  --json artifacts/match5/tuned-clips.json

.venv/bin/python -m pytest worker/tests -q
npm run typecheck
npm test -- --run tests/analysis-contracts.test.ts
npm run stage:worker
```

The fit report records full coefficients, Python/NumPy versions, input and source
hashes, the Git revision and dirty status, metrics, and cross-validation results.
To also reproduce the two extra local regression matches, pass
`--check-manifest artifacts/match5/check-matches.json`; those larger caches remain
local. Compact match4/match5 trajectory, pose, and label fixtures are included for
repeatable regression testing without raw video. No model training is required
at runtime.

The rebuilt app includes the updated worker. Reopening saved analysis does not
rerun segmentation; start a new analysis to apply the change.

Player assignment is a remaining limitation: at approximately 6:28, the current
pose tracker can select a neighboring-table player. Geometry/assignment changes
were evaluated but did not consistently preserve recall across older matches, so
they are not part of this change.
