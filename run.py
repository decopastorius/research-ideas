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
from datetime import datetime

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
    # --prefer-binary: use a ready-made package over building a newer one from source.
    subprocess.check_call([PY, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--prefer-binary", "-r", req])
    with open(stamp, "w") as f:
        f.write(digest)


def serve(background=False):
    sys.path.insert(0, HERE)
    from research_tracker import activity, create_app
    from research_tracker import settings as settings_mod
    from research_tracker.store import Store

    try:
        ensure_venv()  # an update may need new packages (e.g. the menu bar icon)
    except Exception:
        pass
    app = create_app()

    def current_store():
        s = settings_mod.load(app.config["SETTINGS_PATH"])
        return Store(s["roots"], s["name"]) if s["roots"] else None

    def main_store():
        """The store, on the computer that does the automatic work (Settings: main computer); else None."""
        if not settings_mod.load(app.config["SETTINGS_PATH"]).get("main_computer", True):
            return None
        return current_store()

    from research_tracker import reconstruct
    activity.start_background(main_store, os.path.join(HOME, "activity-state.json"), fill_in=reconstruct.fill_in)

    def keep_feed_current():
        """Every few minutes: rewrite the time calendar file (it only changes when entries change), and on a
        Mac bring the chosen Outlook calendar up to date (also catches entries made on the phone)."""
        from research_tracker import (classify, google, maildrop, outlook, outlookflow, outlookfolders, outlookmail,
                                      overlap, sred_drafts, timecal)
        import traceback

        def step(name, fn, *args):
            try:
                fn(*args)
            except Exception:  # one step failing must not stop the others: note it in the log
                print(f"[{datetime.now():%Y-%m-%d %H:%M}] {name} failed:", flush=True)
                traceback.print_exc()

        while True:
            try:
                store = main_store()  # a second computer leaves this to the main one
            except Exception:
                store = None
            if store:
                prefs = settings_mod.load(app.config["SETTINGS_PATH"])
                step("Power Automate email files", maildrop.scan, store, prefs.get("maildrop_folder"))
                step("Outlook project folders", outlookfolders.scan, store)  # the one flow for every project folder
                step("Gmail", google.sync, store, prefs.get("google_url"), prefs.get("google_key"))
                step("Outlook mail (legacy)", outlookmail.scan_if_ready, store, prefs.get("outlook_mail_folder"))
                step("Overlaps", overlap.reconcile_all, store)  # email entries never double-count time you recorded
                step("Activity suggestions", classify.apply_all, store)
                step("SR&ED drafts", sred_drafts.update_all, store)  # empty SR&ED fields of SR&ED projects
                if prefs.get("auto_confirm"):
                    step("Auto-confirm", classify.auto_confirm_all, store)
                step("Outlook calendar (legacy)", outlook.sync_if_ready, store, prefs.get("outlook_calendar"))
                step("Time calendar file", timecal.write_feed, store)
                step("Calendar flow changes", outlookflow.sync, store)
            time.sleep(120)

    threading.Thread(target=keep_feed_current, name="time-calendar", daemon=True).start()
    if background:
        threading.Thread(target=keep_updated, name="updater", daemon=True).start()
        threading.Thread(target=close_starter_window, name="close-window", daemon=True).start()
        refresh_starter()
    else:
        threading.Timer(1.0, webbrowser.open, [URL]).start()
        print(f"Research Tracker is running at {URL}\nLeave this window open while you use it; close it to stop.")
    if background and sys.platform == "darwin":
        import traceback
        try:
            from research_tracker import menubar
            import rumps  # noqa: F401  (installed on macOS)
        except Exception:
            print("Menu bar icon unavailable (couldn't load it):", flush=True)
            traceback.print_exc()
            menubar = None
        if menubar:
            # The menu bar needs the main thread, so the web app runs alongside it.
            web = threading.Thread(target=lambda: app.run(host="127.0.0.1", port=PORT, use_reloader=False),
                                   name="web", daemon=True)
            web.start()
            try:
                print("Starting the menu bar icon.", flush=True)
                menubar.run(current_store, URL)
                return  # Quit chosen from the menu
            except Exception:
                print("Menu bar icon stopped with an error; the app keeps running:", flush=True)
                traceback.print_exc()
                web.join()
                return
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
            restart_background()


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


STARTER = os.path.join(HOME, "start-background.command")


def starter_script():
    """Shell script that starts the background copy from inside Terminal, then closes its window.

    macOS gives a program started from Terminal the same file access as Terminal (which you've
    already allowed to read Dropbox), whereas a program started directly at login gets none.
    """
    q = lambda p: "'" + p.replace("'", "'\\''") + "'"
    return "\n".join([
        "#!/bin/bash",
        "# Started at login by Research Tracker (see run.py). Safe to delete; run 'Stop starting at login' to undo.",
        f"cd {q(HERE)} || exit 1",
        # The app closes this window itself once this script has exited (see close_starter_window).
        f'RT_CLOSE_TTY="$(tty)" PYTHONDONTWRITEBYTECODE=1 nohup {q(PY)} {q(os.path.abspath(__file__))} --background '
        f'>> {q(LOG)} 2>&1 < /dev/null &',
        "disown",
        "sleep 2  # give the app time to start before this window can close",
        "exit 0",
        "",
    ])


CLOSE_WINDOW = """tell application "Terminal"
  repeat with w in windows
    repeat with t in tabs of w
      if tty of t is "%s" then
        close w
        return
      end if
    end repeat
  end repeat
end tell"""


def close_starter_window():
    """Close the Terminal window the starter script ran in (its script has finished by now)."""
    tty = os.environ.pop("RT_CLOSE_TTY", "")
    if not tty.startswith("/dev/"):
        return
    import signal
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # closing the window must not stop the app
    try:
        os.setsid()  # detach from that window, so closing it doesn't ask about a running process
    except OSError:
        pass
    time.sleep(3)
    subprocess.call(["osascript", "-e", CLOSE_WINDOW % tty], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def refresh_starter():
    """Keep an installed starter script current after updates (install_login isn't re-run)."""
    if os.path.exists(STARTER):
        try:
            with open(STARTER) as f:
                if f.read() == starter_script():
                    return
            with open(STARTER, "w") as f:
                f.write(starter_script())
        except OSError:
            pass


def agent_plist():
    return {
        "Label": LABEL,
        # Open the starter in Terminal, hidden and in the background (-g -j).
        "ProgramArguments": ["/usr/bin/open", "-g", "-j", "-a", "Terminal", STARTER],
        "RunAtLoad": True,
    }


def stop_background():
    """Stop any running copy of this app (background, or opened from Terminal)."""
    subprocess.call(["pkill", "-f", os.path.abspath(__file__)], stderr=subprocess.DEVNULL)


def running_version():
    """Version of the code the copy currently answering on PORT loaded ("" for copies too old to say)."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(URL + "_version", timeout=3) as r:
            return json.load(r).get("version", "")
    except Exception:
        return ""


def replace_older_copy():
    """If the copy holding the port runs older code than what's on disk, stop it so this one can start."""
    sys.path.insert(0, HERE)
    import updater
    mine = updater.local_head(HERE) or ""
    if mine and running_version() != mine:
        r = subprocess.run(["lsof", "-ti", f"tcp:{PORT}", "-sTCP:LISTEN"], capture_output=True, text=True)
        for pid in r.stdout.split():
            cmd = subprocess.run(["ps", "-o", "command=", "-p", pid], capture_output=True, text=True).stdout
            if "run.py" in cmd:  # only ever stop a copy of this app
                subprocess.call(["kill", pid])


def install_login():
    """Start Research Tracker in the background whenever you log in to this Mac."""
    if sys.platform != "darwin":
        sys.exit("Starting at login is set up for macOS only.")
    where = protected_location()
    if where:
        sys.exit(f"The Research Tracker folder is inside {where}, which macOS doesn't let programs started at login read.\n"
                 "Move the Research Tracker folder to your home folder (Finder: Go > Home), then run this again from there.")
    ensure_venv()
    os.makedirs(HOME, exist_ok=True)
    with open(STARTER, "w") as f:
        f.write(starter_script())
    os.chmod(STARTER, 0o755)
    uid = os.getuid()
    subprocess.call(["launchctl", "bootout", f"gui/{uid}", AGENT], stderr=subprocess.DEVNULL)  # also stops an older setup
    stop_background()
    os.makedirs(os.path.dirname(AGENT), exist_ok=True)
    with open(AGENT, "wb") as f:
        plistlib.dump(agent_plist(), f)
    if subprocess.call(["launchctl", "bootstrap", f"gui/{uid}", AGENT]) != 0:
        subprocess.call(["launchctl", "load", "-w", AGENT])
    print("Research Tracker will now start by itself when you log in, and is starting now in the background.\n"
          "A Terminal window may flash up for a moment and close; that's expected.\n"
          f"Open it any time at {URL} (or double-click Start Research Tracker).")


def remove_login():
    had = os.path.exists(AGENT)
    if had:
        subprocess.call(["launchctl", "bootout", f"gui/{os.getuid()}", AGENT], stderr=subprocess.DEVNULL)
        os.remove(AGENT)
    stop_background()
    print("Research Tracker will no longer start at login (and has been stopped)." if had
          else "Research Tracker wasn't set to start at login (any background copy has been stopped).")


def restart_background():
    """After an update: start a fresh background copy (it waits for this one to exit), then exit."""
    log = open(LOG, "a")
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--background"], cwd=HERE, stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, start_new_session=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    os._exit(0)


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
        waited = 0
        while already_running():
            if waited == 20:  # still blocked after 20 s: is it an older version that never got restarted?
                replace_older_copy()
            time.sleep(10 if waited >= 20 else 2)
            waited += 2
    if os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(os.path.abspath(VENV)):
        serve(background)
    else:
        ensure_venv()
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")  # keep __pycache__ out of Dropbox
        sys.exit(subprocess.call([PY, os.path.abspath(__file__)] + args + ["--no-update"], env=env))
