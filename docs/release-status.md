# macOS v1.3.0 release verification

Release: [v1.3.0](https://github.com/vivian-wong/TTcut/releases/tag/v1.3.0).
The tag identifies the exact verified source commit; the release's
`verification.json` records its full SHA. Source development uses `macos`.
[Mac setup and development](macos-setup.md) describes installation and reproduction.

## Provenance

The live GitHub `macos` branch was still at
`8de8f9e41aa922983ca0c47ab2fad87c8d25503f` when preparation began.
The local branch was at `1dfb56f`, 21 commits ahead, with additional uncommitted
app/review/scoring/export changes. Those commits and relevant working-tree
changes are preserved in the release history. No reset, force-push, upstream
merge, or new repository was used. Package metadata advanced from 1.2.9 to 1.3.0.

Generated experiment outputs and browser captures were removed from the current
source tree without deleting local copies. Private footage, dependencies, caches,
model binaries, and credentials are excluded from the source commit. Existing
older history was not rewritten. Compact numeric regression fixtures and relocated
legacy annotation files are retained so tests and developer tools remain usable.

## Verified environment

- macOS 15.7.7, Apple Silicon arm64.
- Node 24.11.0, npm 11.6.1; clean `npm ci` from the final lockfile succeeded.
- Electron 43.9.1, Zod 4.6.6, Swift compiler 6.2.4.
- Fresh app-managed Python 3.12.7 environment; PyTorch 2.12.1, NumPy 2.5.1,
  opencv-python 4.13.0.92, MPS acceleration.
- System FFmpeg/ffprobe 7.1.1 with libx264.
- Deployment minimum is macOS 14 because the pinned arm64 Python wheels target
  macOS 14. The Swift helper alone targets macOS 13, which is not sufficient to
  establish whole-app compatibility with macOS 13.

## Checks

- TypeScript typecheck passed.
- JavaScript: 287 tests passed; 28 conditional/integration tests skipped.
- Python: 164 tests passed both locally and in the freshly installed pinned
  runtime (pytest 9.2.0). A nested approximation assertion was made compatible
  with the fresh test environment using NumPy's array comparison.
- Both model files passed the manifest's byte-count and SHA-256 checks before
  packaging and again inside the extracted distribution.
- Packaged startup, Settings, and isolated user-data checks passed. The app copied
  from the DMG was launched with normal sandbox/GPU settings.
- The ZIP-extracted app installed its runtime into a fresh temporary profile,
  automatically calibrated a private 90-second 1280×720 sample, and performed
  real ball and player-pose analysis using the bundled models/helper. It detected
  seven proposed rallies; this is a functional check, not an accuracy benchmark.
- The first three detected rallies exported as individual MP4s, a combined MP4,
  and Premiere-compatible FCP7 XML. Export reported no failed rallies or partial
  success. The combined video was about 19.95 seconds and decoded/played in the
  packaged app; the saved analysis reopened from History.
- The app's deep/strict ad-hoc signature verification passed after the real
  analysis/export workflow. Python bytecode writes inside the bundle are disabled.
- `hdiutil verify` passed; the DMG mounted, its app copied successfully, and the
  mounted image was detached. DMG and ZIP apps contained the same 321 regular
  files, including current worker source, both verified models, and the license.
- App version 1.3.0, bundle ID, macOS 14 minimum, and arm64 executable/helper
  architecture were inspected. Update metadata sizes and SHA-512 hashes were
  checked against the final ZIP and DMG.
- Staged-source media/credential-pattern scan and `git diff --check` passed.

The release assets include checksums and a verification receipt. Publishing uses
a draft first, compares uploaded sizes and SHA-256 digests, downloads the assets
back for checksum verification, and only then makes the release public.

## Limits

Apple Silicon only; no Intel/universal binaries. macOS 14 is the declared minimum
but only macOS 15.7.7 was tested. A fresh app profile/runtime was tested on the
existing Mac, not a separate clean Mac. Python 3.12 and FFmpeg remain external
prerequisites. No Developer ID identity or Apple notarization was used: the app
is ad-hoc signed, and Gatekeeper can require per-app approval. In-app installation
of unsigned updates was not verified. The single `latest-mac.yml` describes only
arm64; no other architecture's metadata was uploaded over it.

After the two runtime security updates, npm audit still reports 58 advisories
across the locked dependency tree (3 low, 18 moderate, 35 high, 2 critical),
including inherited build tools. This release is not a dependency-wide security
upgrade or a claim of an audit-clean tree. Neither detection accuracy across
arbitrary matches nor all export formats, cameras, and hardware were exhaustively tested.

[Historical upstream Windows release status](archive/release-status-windows.md)
is preserved for reference and is not Mac verification evidence.
