#!/usr/bin/env python3
"""Start Research Tracker and open it in your browser.

The first run sets up a private Python environment in ~/.research-tracker
(outside Dropbox, so it doesn't sync). Later runs start in a couple of seconds.

While running, the app also records file activity in your project folders (see
research_tracker/activity.py).

    python3 run.py                 start and open the browser
    python3 run.py --background    start without opening a browser (used at login)
    python3 run.py --install-login start automatically at login on this Mac
    python3 run.py --remove-login  stop starting at login
"""
import hashlib
import os
import plistlib
import socket
import subprocess
import sys
import threading
import time
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.join(os.path.expanduser("~"), ".research-tracker")
VENV = os.path.join(HOME, "venv")
PY = os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")
PORT = int(os.environ.get("RESEARCH_TRACKER_PORT", "5151"))
URL = f"http://127.0.0.1:{PORT}/"
LABEL = "com.researchtracker.app"
AGENT = os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", f"{LABEL}.plist")
LOG = os.path.join(HOME, "log.txt")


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
    print("Setting up Research Tracker (about a minute)…")
    if not os.path.exists(PY):
        subprocess.check_call([sys.executable, "-m", "venv", VENV])
    subprocess.check_call([PY, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", req])
    with open(stamp, "w") as f:
        f.write(digest)


def serve(background=False):
    sys.path.insert(0, HERE)
    from research_tracker import activity, create_app
    from research_tracker import settings as settings_mod
    from research_tracker.store import Store

    app = create_app()

    def current_store():
        s = settings_mod.load(app.config["SETTINGS_PATH"])
        return Store(s["roots"], s["name"]) if s["roots"] else None

    activity.start_background(current_store, os.path.join(HOME, "activity-state.json"))
    if background:
        threading.Thread(target=keep_updated, name="updater", daemon=True).start()
    else:
        threading.Timer(1.0, webbrowser.open, [URL]).start()
        print(f"Research Tracker is running at {URL}\nLeave this window open while you use it; close it to stop.")
    app.run(host="127.0.0.1", port=PORT)


UPDATE_EVERY = 6 * 3600


def keep_updated():
    """Background copy: check GitHub every few hours; after an update, restart into the new version."""
    import updater
    while True:
        time.sleep(UPDATE_EVERY)
        if updater.update(HERE)["updated"]:
            try:
                ensure_venv()  # install anything new the update needs
            except Exception:
                pass
            os._exit(3)  # macOS restarts the background copy (it only does so after a non-zero exit)


def update_before_start(args):
    """Check for a new version before starting; if one was installed, start again with it."""
    if "--no-update" in args:
        return
    sys.path.insert(0, HERE)
    import updater
    result = updater.update(HERE)
    if result["updated"]:
        print(f"Research Tracker updated to version {result['version']}.")
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), "--no-update"] + args)


PROTECTED = ("Documents", "Desktop", "Downloads", "Library/CloudStorage", "Library/Mobile Documents", "Dropbox")


def protected_location():
    """macOS doesn't let programs started at login read these folders, so the app can't live there."""
    home = os.path.expanduser("~")
    for name in PROTECTED:
        base = os.path.join(home, name)
        if HERE == base or HERE.startswith(base + os.sep):
            return name
    return None


def install_login():
    """Start Research Tracker in the background whenever you log in to this Mac."""
    if sys.platform != "darwin":
        sys.exit("Starting at login is set up for macOS only.")
    where = protected_location()
    if where:
        sys.exit(f"The Research Tracker folder is inside {where}, which macOS doesn't let programs started at login read.\n"
                 "Move the Research Tracker folder to your home folder (Finder: Go > Home), then run this again from there.")
    ensure_venv()
    os.makedirs(os.path.dirname(AGENT), exist_ok=True)
    with open(AGENT, "wb") as f:
        plistlib.dump({
            "Label": LABEL,
            "ProgramArguments": [PY, os.path.abspath(__file__), "--background"],
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},  # restart if it crashes, not if it exits normally
            "EnvironmentVariables": {"PYTHONDONTWRITEBYTECODE": "1"},
            "StandardOutPath": LOG, "StandardErrorPath": LOG,
            "WorkingDirectory": HERE,
        }, f)
    uid = os.getuid()
    subprocess.call(["launchctl", "bootout", f"gui/{uid}", AGENT], stderr=subprocess.DEVNULL)
    if subprocess.call(["launchctl", "bootstrap", f"gui/{uid}", AGENT]) != 0:
        subprocess.call(["launchctl", "load", "-w", AGENT])
    print("Research Tracker will now start by itself when you log in, and is starting now in the background.\n"
          f"Open it any time at {URL} (or double-click Start Research Tracker).\n"
          "If macOS asks whether Python may access files in Dropbox, choose Allow: that's how it records file activity.")


def remove_login():
    if os.path.exists(AGENT):
        subprocess.call(["launchctl", "bootout", f"gui/{os.getuid()}", AGENT], stderr=subprocess.DEVNULL)
        os.remove(AGENT)
        print("Research Tracker will no longer start at login (and has been stopped).")
    else:
        print("Research Tracker wasn't set to start at login.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--install-login" in args:
        install_login()
        sys.exit(0)
    if "--remove-login" in args:
        remove_login()
        sys.exit(0)
    background = "--background" in args
    update_before_start(args)
    if already_running():
        if not background:
            webbrowser.open(URL)
            sys.exit(0)
        # Started at login while another copy is open: wait and take over when it closes,
        # rather than exiting (which would leave nothing running once that copy is closed).
        while already_running():
            time.sleep(10)
    if os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(os.path.abspath(VENV)):
        serve(background)
    else:
        ensure_venv()
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")  # keep __pycache__ out of Dropbox
        sys.exit(subprocess.call([PY, os.path.abspath(__file__)] + args + ["--no-update"], env=env))
