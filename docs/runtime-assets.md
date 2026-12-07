# macOS runtime assets (v1.3.0)

See [Mac setup and development](macos-setup.md). This branch builds a Mac app;
[historical Windows runtime documentation](archive/runtime-assets-windows.md)
does not describe its installation process or prove Mac testing.

The app bundles exactly two required models, checked by
`node scripts/verify-model-assets.mjs` against `resources/model-manifest.json`:

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| table_analyze.pt | 99028986 | 160e1a9b2d0236b501dc4a4d38bbfb39315eeef6de5d8c11770452623ff102df |
| blurball_best.pt | 6156034 | 3545206c7155194ea654899d33579c88c9fd8e82c632cbdbae3b0c0ec3f2985f |

Both are available from the [v1.3.0 release](https://github.com/vivian-wong/TTcut/releases/tag/v1.3.0)
for source builds. They also reside in `Contents/Resources/resources/models`
in the app. No `analyze.pt` or `TrackNet_best.pt` is needed.

The native arm64 pose helper is compiled from `native/pose/extract_pose.swift`
at packaging time and shipped at `Contents/Resources/pose/extract_pose`.
Python worker sources and their license notices are shipped in `Contents/Resources/worker`.

Python and FFmpeg are external prerequisites, not installer payloads. Settings
creates the analysis venv under `~/Library/Application Support/ttcut/installation/data/components/analysis-runtime/macos-py312/macos`
from a locally installed Python 3.12, using `worker/requirements-macos-arm64.txt`.
It checks Python 3.12.x, torch 2.12.1, NumPy 2.5.1 and OpenCV 4.13.0.
CPU/MPS is selected by actual runtime checks. Windows CUDA ZIPs and their wheel
lock do not participate in Mac setup. Keep the base Python installation available;
the venv refers to it and is not a standalone portable Python distribution.

The original license and model-rights records remain intact. Those inherited
records do not establish new rights for additional model files.
