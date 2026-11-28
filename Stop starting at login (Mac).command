#!/bin/bash
# macOS: double-click to stop Research Tracker starting by itself at login.
cd "$(dirname "$0")" || exit 1
python3 run.py --remove-login
read -r -p "Press Return to close."
