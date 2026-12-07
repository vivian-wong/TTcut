# TTcut for Mac: install, develop, and build

This guide applies to `vivian-wong/TTcut`, branch **macos**, release **v1.3.0**.
The app is displayed as **Vivian's TT Cutting Tool**. The default `main` branch
contains the older upstream application; `linux-macos` is an earlier Python prototype.

## Install the app

The published DMG and ZIP are **Apple Silicon (arm64) only**, with a macOS 14+
deployment target (the pinned PyTorch/NumPy wheels require macOS 14). Release verification was performed on macOS 15.7.7; macOS 14 and Intel Macs were not tested. There is no Intel or universal release.

1. Download the DMG or ZIP and `SHA256SUMS.txt` from
   [v1.3.0](https://github.com/vivian-wong/TTcut/releases/tag/v1.3.0).
2. Verify the downloaded file in Terminal, for example:
   `shasum -a 256 Vivian-TT-Cutting-Tool-1.3.0-arm64.dmg`.
   Compare the full value with the matching line in `SHA256SUMS.txt`.
3. Open the DMG and drag **Vivian's TT Cutting Tool.app** to Applications, or
   unzip the ZIP and move its app to Applications. Run the copied app, not the DMG copy.
4. This release has **no Developer ID signature and is not notarized**. macOS may
   block the first launch. After attempting to open it, use System Settings →
   Privacy & Security → Open Anyway for this app if you trust this release.
   See [Apple’s Gatekeeper guidance](https://support.apple.com/en-us/102445).
   Do not disable Gatekeeper system-wide.
5. Install Python 3.12 and FFmpeg before analysis. If Homebrew is already installed:

   ```sh
   brew install python@3.12 ffmpeg
   ```

   Python must be the native arm64 build. A Python 3.12 installer from python.org
   in `/Library/Frameworks/Python.framework/Versions/3.12` is also detected.
   FFmpeg and ffprobe must both be available; the app searches `/opt/homebrew/bin`,
   `/usr/local/bin`, and PATH. A build with libx264 is supported.
6. Open Settings → Local components and install the analysis component. It creates
   a private virtual environment from the installed Python and downloads the
   pinned packages from PyPI. Internet and several GB of free space are needed.
   FFmpeg already installed above is detected automatically. The app's FFmpeg
   install button requires Homebrew on its process PATH; installing it in Terminal
   first avoids Finder PATH differences.
7. Once both local components are available, select an MP4/MOV, run automatic or
   manual table calibration, analyze, review the proposed rallies, and export.
   Manual cutting also supports creating clip boundaries without detection.

The installer bundles both model files and the Apple Vision pose extractor.
It does **not** bundle Python, PyTorch, or FFmpeg. After setup, video work runs
locally and can run offline. Automatic scores and rally boundaries need review.
Use the release downloads for updates; in-app unsigned-update installation has
not been verified.

Settings, history, and installed components live under
`~/Library/Application Support/ttcut`; replacing the app does not replace them.
Source footage is never included in the release. Outputs are placed beside the
selected video unless a save destination is requested. Use a writable folder.

## Get the editable source

Install Git/Xcode Command Line Tools (`xcode-select --install`) and Node.js.
The release was built with Node **24.11.0**, npm **11.6.1**, and Swift **6.2.4**.
`.nvmrc` selects Node 24.11.0. The declared Node minimum is 22.12.0 (npm 10+),
but that alternative toolchain was not used for this release.

```sh
git clone --branch macos https://github.com/vivian-wong/TTcut.git
cd TTcut
# Optional: reproduce the published source exactly rather than the moving branch.
git switch --detach v1.3.0
# Create your own branch before editing.
git switch -c my-mac-changes
# If using nvm:
nvm install
nvm use
npm ci
# Download the pinned development Electron binary (also downloaded on first use).
node node_modules/electron/install.js
```

Keep `LICENSE`, `THIRD_PARTY_NOTICES.md`, and model/worker license notices.

## Obtain the two required models

Models are separate release assets and are also inside the installed app.
They are excluded from Git and GitHub's automatically generated source archives.
Download `table_analyze.pt` and `blurball_best.pt` from the **v1.3.0** release into
`resources/models/`, then run:

```sh
node scripts/verify-model-assets.mjs
```

Alternatively copy from the installed application:

```sh
TTCUT_TABLE_ANALYZE_SOURCE="/Applications/Vivian's TT Cutting Tool.app/Contents/Resources/resources/models/table_analyze.pt" \
TTCUT_BLURBALL_SOURCE="/Applications/Vivian's TT Cutting Tool.app/Contents/Resources/resources/models/blurball_best.pt" \
node scripts/fetch-model-assets.mjs
node scripts/verify-model-assets.mjs
```

Despite its name, `fetch-model-assets.mjs` only copies existing local files when
the destination is missing. It does not download weights. The authoritative sizes
and SHA-256 values are in `resources/model-manifest.json`. `analyze.pt` and
`TrackNet_best.pt` are retired and are not required.

## Run and edit

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r worker/requirements-macos-arm64.txt
npm run build:pose
npm start
```

For an explicit interpreter, use `TTCUT_PYTHON="$PWD/.venv/bin/python" npm start`.
You can instead let Settings install the analysis runtime. The pins used by the
Mac app are Python 3.12.x, PyTorch 2.12.1, NumPy 2.5.1, and opencv-python
4.13.0.92. Do not substitute a newer NumPy: runtime validation checks these versions.
FFmpeg remains a separate prerequisite.

- `src/renderer`: React interface, review timeline, scoreboard, and styles.
- `src/domain`: clip, score, and XML logic.
- `src/main`: Electron, files, component installation, analysis, and export.
- `worker/ttcut_worker`: Python table/ball/rally analysis.
- `native/pose/extract_pose.swift`: Apple Vision pose extraction.

Vite refreshes renderer changes during development. Restart `npm start` after
main/preload changes if needed. Rebuild the pose helper after changing Swift.

## Verify and build

```sh
.venv/bin/python -m pip install pytest
npm run typecheck
npm test
.venv/bin/python -m pytest worker/tests -q
TTCUT_MAC_ARCH=arm64 npm run make
npm run test:e2e:packaged
```

`make` verifies weights, stages worker code and license metadata, compiles the
pose helper for the selected architecture, packages Electron, and writes DMG,
ZIP, blockmaps, and `latest-mac.yml` into `out/make/`. It does not commit, tag,
or publish. `npm run package:mac` produces just the app; `npm run test:e2e`
rebuilds that app then runs the packaged startup test. `verify:release` and
`make:official` are inherited **Windows** commands, not Mac release gates.

To run optional real-video verification against the packaged app:

```sh
TTCUT_MAC_REAL_VIDEO="/absolute/path/to/a-private-test-copy.mp4" \
TTCUT_MAC_INSTALL_RUNTIME=1 npm run test:e2e:packaged
```

This uses a fresh temporary profile, installs the pinned analysis runtime, runs
automatic calibration and ball/pose analysis, exports up to three rallies as
individual MP4s, a combined MP4 and XML, checks playback, and reopens History.
It writes outputs next to the test copy. `output/release-verification/receipt.json`
is local evidence, not a release asset. Without the environment variables, only
startup/settings/profile-isolation checks run. Private match footage is not in Git.

Default `make` builds have an ad-hoc bundle signature for integrity, but no
Developer ID signing or notarization. The existing
`TTCUT_MAC_SIGNING_IDENTITY` option requests signing with an installed identity;
it does not implement notarization. This release did not use that option.
The build scripts retain x64 options for development, but no Intel artifact is
published or claimed tested. `latest-mac.yml` is shared between architectures:
if building another architecture later, use separate output directories and
merge/verify update metadata deliberately. Never upload one architecture's file
over the other's without reviewing every URL, size, and SHA-512 entry.
