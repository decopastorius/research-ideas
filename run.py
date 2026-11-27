#!/usr/bin/env python3
"""Start Research Tracker and open it in your browser.

The first run sets up a private Python environment in ~/.research-tracker
(outside Dropbox, so it doesn't sync). Later runs start in a couple of seconds.
"""
import hashlib
import os
import socket
import subprocess
import sys
import threading
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.join(os.path.expanduser("~"), ".research-tracker")
VENV = os.path.join(HOME, "venv")
PY = os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")
PORT = int(os.environ.get("RESEARCH_TRACKER_PORT", "5151"))
URL = f"http://127.0.0.1:{PORT}/"


def already_running():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def ensure_venv():
    req = os.path.join(HERE, "requirements.txt")
    with open(req, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    stamp = os.path.join(VENV, ".requirements-sha256")
    if os.path.exists(PY) and os.path.exists(stamp) and open(stamp).read() == digest:
        return
    print("First run: setting up Research Tracker (about a minute)…")
    if not os.path.exists(PY):
        subprocess.check_call([sys.executable, "-m", "venv", VENV])
    subprocess.check_call([PY, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", req])
    with open(stamp, "w") as f:
        f.write(digest)


def serve():
    sys.path.insert(0, HERE)
    from research_tracker import create_app
    app = create_app()
    threading.Timer(1.0, webbrowser.open, [URL]).start()
    print(f"Research Tracker is running at {URL}\nLeave this window open while you use it; close it to stop.")
    app.run(host="127.0.0.1", port=PORT)


if __name__ == "__main__":
    if already_running():
        webbrowser.open(URL)
        sys.exit(0)
    if os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(os.path.abspath(VENV)):
        serve()
    else:
        ensure_venv()
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")  # keep __pycache__ out of Dropbox
        sys.exit(subprocess.call([PY, os.path.abspath(__file__)], env=env))
