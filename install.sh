#!/usr/bin/env bash
set -eu

if command -v python3.12 >/dev/null 2>&1; then
  PYTHON=python3.12
else
  PYTHON=python3
fi
VENV=".venv"

"$PYTHON" -c 'import sys; sys.exit("PongCut requires Python 3.12") if sys.version_info[:2] != (3, 12) else None'

"$PYTHON" -m venv "$VENV"
VENV_PYTHON="$VENV/bin/python"
"$VENV_PYTHON" -m pip install --upgrade pip

SYSTEM="$(uname -s)"
MACHINE="$("$PYTHON" -c 'import platform; print(platform.machine())')"
REQUIREMENTS="requirements-modern.txt"
if [ "$SYSTEM" = "Darwin" ] && [ "$MACHINE" = "x86_64" ]; then
  REQUIREMENTS="requirements-intel-mac.txt"
fi

"$VENV_PYTHON" -m pip install -r "$REQUIREMENTS"
"$VENV_PYTHON" -m pip install --no-deps -e .
"$VENV_PYTHON" -c 'from pongcut.assets import verify_models; verify_models(); print("PongCut BlurBall model verified.")'

echo "Activate with: source .venv/bin/activate"
echo "Run with: pongcut match.mp4"
