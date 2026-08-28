#!/usr/bin/env bash
set -eu

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

case "$(uname -s)" in
  Darwin|Linux) ;;
  *) echo "TTcut supports macOS and Linux only." >&2; exit 1 ;;
esac

if command -v python3.12 >/dev/null 2>&1; then
  PYTHON=python3.12
else
  PYTHON=python3
fi
VENV=".venv"

"$PYTHON" -c 'import sys; sys.exit("TTcut requires Python 3.12") if sys.version_info[:2] != (3, 12) else None'

if [ ! -x "$VENV/bin/python" ]; then
  "$PYTHON" -m venv "$VENV"
fi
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
"$VENV_PYTHON" -c 'from pongcut.assets import verify_models; verify_models(); print("TTcut BlurBall model verified.")'

echo "Activate with: source .venv/bin/activate"
echo "Run with: ttcut match.mp4"
