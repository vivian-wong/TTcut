# TTcut for macOS and Linux

This repository is a small, cross-platform port of the core workflow from
[WeiyePlayer/TTcut](https://github.com/WeiyePlayer/TTcut). It runs locally on
macOS and Linux, detects table-tennis ball trajectories with BlurBall, groups
valid rallies, and exports a finished MP4 plus JSON metadata. Videos and
analysis results stay on the local machine.

The upstream application is a Windows Electron application with automatic
table calibration and a larger editing UI. This port deliberately keeps the
portable analysis path: it tracks the full frame, so it does not require the
upstream table-analysis model or a calibration step. It provides both a
terminal workflow and an optional small native window.

## Requirements

- macOS or Linux
- Python 3.12
- The BlurBall checkpoint `models/blurball_best.pt`
- A graphical session and Tk for `ttcut --gui` (the terminal workflow is
  headless)

The expected checkpoint is 6,156,034 bytes with SHA-256
`3545206c7155194ea654899d33579c88c9fd8e82c632cbdbae3b0c0ec3f2985f`.
The model is intentionally ignored by Git; keep it in `models/` or point
`TTCUT_BLURBALL_WEIGHTS` at a verified copy.

## Install

```bash
./install.sh
source .venv/bin/activate
```

`install.sh` selects the Intel macOS dependency set when needed and the
modern CPU/MPS-compatible set on Apple Silicon and Linux. FFmpeg is supplied
by `imageio-ffmpeg`, with a system `ffmpeg` fallback.

## Run

Use the terminal workflow:

```bash
ttcut path/to/match.MOV --mode highlights --threshold 5
ttcut path/to/match.mp4 --mode all --device auto
```

Or open the optional native window:

```bash
ttcut --gui
# equivalent: python -m ttcut --gui
```

`auto` selects CUDA, Apple MPS, or CPU. Use `--device cpu` if a GPU runtime
is unavailable or unreliable. Highlight mode keeps rallies with more than
3, 5, or 7 detected bounces; `all` keeps every valid detected rally.

Outputs are written beside the source video. TTcut never overwrites an
existing result: `match_ttcut.mp4`, `match_ttcut_2.mp4`, and so on are used as
needed, with a matching JSON metadata file.

## Development

```bash
source .venv/bin/activate
python -m unittest discover -v
python -m compileall -q pongcut ttcut ttcut_worker
```

The original `pongcut` command and `bettercut.py` entry point remain as
compatibility shims for the initial prototype. New work should use `ttcut`.

## Fork and license

The upstream project is GPL-3.0. This port keeps the local model and TrackNet
notices that accompanied the prototype; see `LICENSE.blurball.txt` and
`LICENSE.tracknet.txt`. The upstream reference and its current Windows
implementation are available at
<https://github.com/WeiyePlayer/TTcut>.
