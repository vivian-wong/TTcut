$ErrorActionPreference = "Stop"

if (Get-Command py -ErrorAction SilentlyContinue) {
    py -3.12 -m venv .venv
} else {
    python -m venv .venv
}

$VenvPython = Join-Path (Get-Location) ".venv\Scripts\python.exe"
& $VenvPython -c "import sys; sys.exit('PongCut requires Python 3.12') if sys.version_info[:2] != (3, 12) else None"
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r requirements-modern.txt
& $VenvPython -m pip install --no-deps -e .
& $VenvPython -c "from pongcut.assets import verify_models; verify_models(); print('PongCut BlurBall model verified.')"

Write-Host "Activate with: .\.venv\Scripts\Activate.ps1"
Write-Host "Run with: pongcut match.mp4"
