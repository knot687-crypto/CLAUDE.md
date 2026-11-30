#!/usr/bin/env bash
# One-time setup for Linux and macOS: creates a virtual environment, installs
# the dependencies and runs the setup wizard (bot token, permissions, invite link).
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "Python 3.10 or newer is required. Install it first (e.g. sudo apt install python3 python3-venv)."
  exit 1
fi
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else "Python 3.10 or newer is required, found " + sys.version.split()[0])'

if [ ! -x .venv/bin/python ]; then
  if ! "$PYTHON" -m venv .venv; then
    echo "Could not create a virtual environment. On Debian/Ubuntu run: sudo apt install python3-venv"
    exit 1
  fi
fi

.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo
  echo "NOTE: ffmpeg is not installed. Install it so the bot can shrink videos that are too big for Discord:"
  echo "  Debian/Ubuntu: sudo apt install ffmpeg    Fedora: sudo dnf install ffmpeg    macOS: brew install ffmpeg"
  echo
fi

.venv/bin/python -m dlbot setup
