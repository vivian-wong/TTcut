# TTcut for Mac v1.3.0

First downloadable Mac release of Vivian's current TTcut fork, displayed as
**Vivian's TT Cutting Tool**. Source: the `macos` branch of
[vivian-wong/TTcut](https://github.com/vivian-wong/TTcut/tree/macos).
This preserves the 21 local commits after the August 28, 2026 Mac import and the
subsequent local review, scoring, export, and interface changes. No upstream merge.

## Changes since the uploaded v1.2.9 source

- Manual cutting, joined recordings, playback speed control, and full-pass analysis.
- Ball and player-pose rally segmentation, table recovery, and non-rally filtering.
- Saved review edits, undo/redo, favorite clips and favorite markers in Premiere XML.
- Match score reconstruction with editable point outcomes, reverse review order,
  and persistent scoreboards across clip boundaries and exports.
- Clear export filenames, individual rally clips, combined video and FCP7 XML.
- Current Mac name/icon, native window controls, and preserved existing user data.
- Release build compiles the native pose helper and seals the completed bundle
  with a verified ad-hoc signature; Python workers no longer write bytecode
  inside the bundle. Local footage, captures, and caches are excluded.
- Electron updated from 43.1.1 to 43.9.1 and Zod to 4.6.6 for same-major security
  fixes. The remainder of the existing dependency tree is retained.

## Installation and source development

Download the arm64 DMG or ZIP and verify it with `SHA256SUMS.txt`.
Follow [Mac setup and development](macos-setup.md) for Python 3.12/FFmpeg setup,
first launch, model staging, editable source, and reproducible build commands.
Both required models are included in the app and available as separate release
assets for source builds. GitHub's source archives do not contain the weights.

## Scope and limitations

- Apple Silicon arm64 only. macOS 14+ deployment target; verified on macOS 15.7.7.
  No Intel/universal installer, or macOS 14 hardware verification.
- Ad-hoc signed for bundle integrity; **no Developer ID signature and no Apple
  notarization**. Gatekeeper may require a per-app Open Anyway confirmation.
- Python 3.12 and FFmpeg are separate prerequisites. Settings installs pinned
  Python analysis dependencies over the network. The app includes the models
  and native pose helper, not a self-contained Python/FFmpeg distribution.
- Detection and inferred scores require human review. Private test footage is
  deliberately not included in the source or release.
- In-app unsigned-update installation is not verified; use release downloads.
- The inherited development/build dependency tree still has npm audit advisories;
  this release does not claim an audit-clean dependency tree or a full security audit.

See [release verification](release-status.md) for the actual checks and results.
