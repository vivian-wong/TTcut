# BetterCut

Put `blurball_best.pt` in `models/`.

    python3.12 -m venv .venv   # macOS/Linux; use: py -3.12 -m venv .venv on Windows
    source .venv/bin/activate       # macOS/Linux
    .venv\Scripts\Activate.ps1     # Windows PowerShell
    python -m pip install -r requirements.txt
    python bettercut.py --video_path IMG_4833.MOV

The command creates `IMG_4833_bettercut.mp4` and `IMG_4833_bettercut.json`. It tracks the full frame with BlurBall, needs no table model or calibration, and keeps rallies with more than one detected bounce. Edit `config.json` only if the 0.5-second pre-roll or 0-second post-roll should change.
