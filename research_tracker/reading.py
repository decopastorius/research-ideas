"""Reading time: which PDF (or document) in a project folder you have in front of you (Mac).

PDF readers don't leave a trace in the folder when you only read a file, so once a minute the Mac
app asks: which app is in front, and if it's a PDF reader (Preview, Acrobat, Skim, PDF Expert) or
Word, which document is it showing? If that file is inside a project folder and you've used the
keyboard or mouse in the last few minutes, it's recorded in the project's activity log as reading.
Reading then forms work sessions like saves do, and appears under "Work without a time entry".

Only the file's name and the time are recorded. The checks need no extra permission except that,
the first time, macOS asks whether Terminal may control Preview (or the other reader): Allow.
"""
import os
import subprocess
import threading
import time
from datetime import datetime

from . import activity

IDLE_SECONDS = 300      # no keyboard or mouse for this long: you're not reading
RECORD_EVERY = 240      # one reading event per file every few minutes keeps the session's end accurate

# bundle id -> AppleScript returning the POSIX path of the front document ("" if none)
READERS = {
    "com.apple.Preview": 'tell application id "com.apple.Preview" to return path of front document',
    "net.sourceforge.skim-app.skim": 'tell application id "net.sourceforge.skim-app.skim" to return POSIX path of (file of front document as alias)',
    "com.adobe.Reader": 'tell application id "com.adobe.Reader" to return POSIX path of (file alias of active doc as alias)',
    "com.adobe.Acrobat.Pro": 'tell application id "com.adobe.Acrobat.Pro" to return POSIX path of (file alias of active doc as alias)',
    "com.readdle.PDFExpert-Mac": 'tell application id "com.readdle.PDFExpert-Mac" to return path of front document',
    "com.microsoft.Word": 'tell application id "com.microsoft.Word" to return POSIX path of (full name of active document)',
}


def front_app():
    """Bundle id of the app in front (needs the Mac's AppKit, installed with the menu bar icon)."""
    try:
        from AppKit import NSWorkspace
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return str(app.bundleIdentifier() or "") if app else ""
    except Exception:
        return ""


def idle_seconds():
    """Seconds since the last keyboard or mouse input."""
    try:
        out = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    for line in out.splitlines():
        if "HIDIdleTime" in line:
            try:
                return int(line.split("=")[-1].strip()) / 1e9
            except ValueError:
                return 0
    return 0


def front_document(bundle):
    script = READERS.get(bundle)
    if not script:
        return ""
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


class Reading:
    """Turns "this file is in front" observations into activity-log events, a few minutes apart."""

    def __init__(self):
        self.last = {}  # real path -> time recorded

    def project_for(self, store, path):
        real = os.path.realpath(path)
        for proj in store.projects():
            base = os.path.realpath(proj["path"])
            if real.startswith(base + os.sep) and proj["writable"]:
                return proj, os.path.relpath(real, base).replace(os.sep, "/")
        return None, None

    def observe(self, store, path, now=None):
        """Record reading `path` (if it's in a project). Returns the project key it was recorded for."""
        now = now or time.time()
        if not path or not os.path.isfile(path):
            return None
        proj, rel = self.project_for(store, path)
        if not proj or rel.split("/")[0].lower() in activity.APP_DIRS:
            return None
        real = os.path.realpath(path)
        if now - self.last.get(real, 0) < RECORD_EVERY:
            return None
        self.last[real] = now
        activity.append_events(proj, [{"t": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
                                       "kind": "file", "path": rel, "read": True}])
        activity.write_sessions(proj)
        return proj["key"]


def start_background(get_store, interval=60):
    """Check once a minute, in a daemon thread (Mac only)."""
    reading = Reading()

    def loop():
        while True:
            try:
                bundle = front_app()
                if bundle in READERS and idle_seconds() < IDLE_SECONDS:
                    store = get_store()
                    if store and store.roots:
                        reading.observe(store, front_document(bundle))
            except Exception:  # never let one bad check stop it
                pass
            time.sleep(interval)

    t = threading.Thread(target=loop, name="reading", daemon=True)
    t.start()
    return t
