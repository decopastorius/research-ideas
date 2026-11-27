#!/bin/bash
# macOS: double-click to start Research Tracker.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is needed. Install it from https://www.python.org/downloads/ and try again."
  read -r -p "Press Return to close."
  exit 1
fi
PYTHONDONTWRITEBYTECODE=1 python3 run.py || read -r -p "Something went wrong (see above). Press Return to close."
