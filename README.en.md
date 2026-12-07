# TTcut

<p align="center"><img src="public/ttcut-icon.png" alt="TTcut icon" width="160"></p>

[简体中文](README.md) | **English**

TTcut is a local automatic table-tennis video cutter for players and enthusiasts. It locates the ball, detects bounce events and valid rallies, then exports edited clips using the selected cutting mode.

Videos, analysis results, and history stay on the local computer. TTcut requires no account, uploads no video, and collects no telemetry. An internet connection is required when installing the resources needed for the first run; analysis, preview, and cutting can run offline after setup.

> This fork targets Apple Silicon Macs (arm64) only. Intel Macs are not supported. The current application version is `v1.3.0`.

## Download and installation

Download [v1.3.0 for Apple Silicon](https://github.com/vivian-wong/TTcut/releases/tag/v1.3.0)
(DMG or ZIP). The app is named **Vivian's TT Cutting Tool** and targets macOS 14+.
It has no Developer ID signature and is not notarized.

Install Python 3.12 and the video-processing tool listed in the guide below,
then install the pinned analysis component from Settings. Both model files are bundled. Follow the complete
[Mac installation and development guide](docs/macos-setup.md) for first launch,
prerequisites, model downloads, editing, testing, and packaging.

## What's new in v1.3.0

- Manual cutting, joining recordings, adjustable playback speed, and saved review edits.
- Ball/pose rally segmentation and filtering of non-rally clips.
- Favorite clips, undo/redo, and favorite labels in Premiere XML.
- Reviewed match scores, point-winner corrections, and scoreboard video export.
- Current Mac branding and verified arm64 DMG/ZIP packaging.

See [release notes](docs/release-notes-v1.3.0.en.md) and [verification status](docs/release-status.md).

## Contact the author on WeChat: m2924931661

Feedback, bug reports, and feature suggestions are welcome.

## Usage

### 1. Select a video and calibrate the table

- In Automatic cutting, select or drag in one `.mp4` file.
- Automatic calibration samples the video and detects the table by default.
- Switch to manual calibration when adjustment is needed, then select a clear frame on the timeline.
- Click the four corners in this order: top-left, top-right, bottom-right, bottom-left. Drag numbered points to correct them.
- Confirm that the points do not overlap, cross the frame boundary, or use the wrong order, then start analysis.
- During calibration or mode selection, use Back in the top-left title bar to choose another video.

![Four-corner table calibration](docs/images/calibration.png)

### 2. Wait for local analysis

The analysis page reports real processing progress. A running task can be cancelled. When closing TTcut during a task, choose whether to exit, minimize, or keep the task running. If no valid rally is found, recalibrate the table or choose another video.

### 3. Choose a cutting mode

- **All rallies**: export every valid rally.
- **Highlights**: retain rallies whose bounce-based count exceeds the selected threshold of 3, 5, or 7.
- **Custom**: open the dedicated timeline to select rallies individually, preview each clip, and adjust its start and end boundaries. You can also create or delete rally clips manually and choose combined MP4, independent MP4, or Premiere-importable FCP7 XML output.

![Choose a cutting mode](docs/images/cutting-modes.png)

### 4. Set boundaries and export

For All rallies and Highlights, choose pre-roll and post-roll durations in Settings. Custom mode lets you adjust each clip's start and end directly on its dedicated timeline before exporting. Custom export can retain the combined MP4 and optionally create one MP4 per rally and a Premiere-importable FCP7 XML. Results are stored beside the source video:

- `match.mp4` becomes `match - all rallies.mp4`.
- Existing names are preserved; TTcut uses `match - all rallies (2).mp4`, `match - all rallies (3).mp4`, and so on.
- After export, play the result directly or reveal it in Finder.

In Custom review, press **F** while the red playhead is inside a selected rally to
toggle its favorite status, or click the **star** beside a rally in the left panel.
Favorites are saved with the review and support Undo/Redo. Favoriting is separate
from selecting a clip for export. Exported XML names favorite clips
`Rally 001 [Favorite]` (including linked audio), so search for `Favorite` in your
video editor. The source filename and clip timing stay the same.

To add a scoreboard to a reviewed match, enter the player names and each game's
final score in Player A–Player B order (for example, `9-11, 13-15, 7-11`), then
click **Generate from selected rallies**. Previously unchecked clips become
non-points. The generated scores are estimates from the final score and available
bounce evidence; review each rally's **Point winner** and choose a player,
**Not a point**, or the ordered winners of two points in a merged clip. Choose
**Auto** to release a correction. Confirmed outcomes stay fixed while the remaining
draft scores update; incompatible corrections show an error instead of being ignored.

Use **Last rally first** to review backward from the result. Corrections are saved
with the review in History. The live scoreboard appears at the bottom right, as it
does in exports. Unchecking a rally after scoring omits its video but preserves its
point in the match score. Export a combined video, then choose **Save video with
score** in the result preview to burn in the reviewed scoreboard.

### 5. History

Completed analyses are saved locally with a first-frame thumbnail, including analyses that found zero rallies. If the source video has not moved or changed, opening a history entry returns directly to cutting mode without rerunning analysis.

### 6. Batch tasks

Select multiple MP4 files in Batch tasks. On entry, TTcut automatically calibrates each video in list order; successful items wait in the ready state. A failed item shows “Calibration failed / Calibrate manually” on its cover and opens the reusable four-point calibration page when clicked. Completing calibration returns to the same queue with its state preserved. “Start analysis and cutting” processes ready items only, so items waiting for manual calibration do not block the rest. Outputs are stored beside their source videos.

## Cutting rules

The analysis worker proposes rally boundaries using ball and player-pose evidence.
Review those boundaries before export. Current exports preserve one clip per rally;
custom cuts use the reviewed start/end times. Old upstream five-second merging
rules do not describe this branch's current behavior.

## Local analysis

The installer includes the ball- and table-recognition resources required at runtime, so model weights do not need to be downloaded separately. Local analysis is responsible for:

- automatic or manual table calibration and coordinate mapping;
- locating the ball and detecting bounce events;
- organizing valid rallies with shared table-region, timing, and rally rules;
- selecting GPU acceleration or CPU processing according to the local environment.

Runtime resources are installed under `<root>/data/components`. Models shipped with the application are checked against fixed sizes and SHA-256 values before packaging.

## Video processing

Video processing is responsible for:

- validating MP4 rotation, duration, resolution, frame rate, audio/video streams, and keyframes;
- creating and joining clips according to rally boundaries;
- using lossless copying at safe boundaries and one accurate re-encode otherwise;
- preserving resolution, orientation, aspect ratio, and color information while validating duration, audio/video synchronization, and playability.

Regular videos use the default processing configuration. An optional video-processing extension can be installed from Settings when high-resolution re-encoding is required; TTcut falls back to the default configuration if the extension is missing or damaged. Lower-resolution videos are never upscaled.

## Run from source

Clone the **macos** branch, not the default `main` branch:

```sh
git clone --branch macos https://github.com/vivian-wong/TTcut.git
cd TTcut
npm ci
```

Before `npm start`, install the prerequisites, verified model files, and pose helper
as described in [Mac setup and development](docs/macos-setup.md).
The release was built with Node 24.11.0 and npm 11.6.1. `npm run make` produces
local DMG/ZIP files; it does not publish a release.

## Known limitations

- The single-video workflow handles one MP4 or MOV at a time; Batch tasks accepts multiple MP4/MOV files and runs a serial “calibrate first, then process” queue with manual recovery for failed items.
- The displayed count is a bounce-event proxy, not a ground-truth paddle-hit count.
- The macOS distribution supports Apple Silicon arm64 only; Intel Macs are not supported. The video-processing tool and Python are kept outside the replaceable app bundle so updates do not invalidate local resources.

More implementation and release documentation is available under [`docs`](docs).

## Support the project

If TTcut is useful to you, contributions are appreciated. Thank you for your support.

Afdian: https://ifdian.net/a/weiye
