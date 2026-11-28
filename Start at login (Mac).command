#!/bin/bash
# macOS: double-click once so Research Tracker starts by itself whenever you log in
# (it then runs in the background and records file activity in your project folders).
cd "$(dirname "$0")" || exit 1
python3 run.py --install-login
read -r -p "Press Return to close."
