#!/usr/bin/env bash
# Starts the bot (run ./setup.sh once first).
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Run ./setup.sh first."
  exit 1
fi
exec .venv/bin/python -m dlbot "$@"
