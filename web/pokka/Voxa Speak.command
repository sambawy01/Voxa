#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [ ! -f .venv/.ready ]; then
  python3.12 -m venv .venv
  .venv/bin/python -m pip install --only-binary=:all: pokka-tts==1.0.5 certifi
  touch .venv/.ready
fi
exec .venv/bin/python local.py
