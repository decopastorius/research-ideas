"""Per-computer settings (your name and where your project folders are).

Stored outside Dropbox, in ~/.research-tracker/settings.json, because each
computer may have Dropbox in a different place.
"""
import glob
import json
import os

DEFAULT_PATH = os.path.join(os.path.expanduser("~"), ".research-tracker", "settings.json")


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    return {"name": data.get("name", ""), "roots": [r for r in data.get("roots", []) if r],
            # Delete email exports from Dropbox once their details have been recorded.
            "delete_imported_email": data.get("delete_imported_email", True),
            # Outlook for Mac calendar that time entries are written into ("" = off).
            "outlook_calendar": data.get("outlook_calendar", ""),
            # Outlook for Mac mail folder whose project subfolders are logged as time ("" = off).
            "outlook_mail_folder": data.get("outlook_mail_folder", ""),
            # Gmail / Google Calendar through your own Google script (google/ResearchTracker.gs)
            "google_url": data.get("google_url", ""), "google_key": data.get("google_key", ""),
            # Optional: a synced folder (e.g. OneDrive) where a Power Automate flow writes email files
            "maildrop_folder": data.get("maildrop_folder", ""),
            # The computer that does the automatic work (file activity, emails, calendar, SR&ED documents).
            # Untick on a second computer: it then only shows and edits records and runs the timer.
            "main_computer": data.get("main_computer", True),
            # Confirm high-confidence activity suggestions after a day without asking (off: you confirm them).
            "auto_confirm": data.get("auto_confirm", False)}


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def find_dropbox():
    """Best guess at this computer's Dropbox folders, from Dropbox's own info.json."""
    home = os.path.expanduser("~")
    infos = [os.path.join(home, ".dropbox", "info.json")]
    for var in ("APPDATA", "LOCALAPPDATA"):
        if os.environ.get(var):
            infos.append(os.path.join(os.environ[var], "Dropbox", "info.json"))
    found = []
    for info in infos:
        try:
            with open(info, encoding="utf-8") as f:
                for account in json.load(f).values():
                    if isinstance(account, dict) and account.get("path"):
                        found.append(account["path"])
        except (OSError, ValueError):
            pass
    found += glob.glob(os.path.join(home, "Library", "CloudStorage", "Dropbox*"))
    found.append(os.path.join(home, "Dropbox"))
    seen = []
    for p in found:
        if os.path.isdir(p) and p not in seen:
            seen.append(p)
    return seen


def suggested_root():
    boxes = find_dropbox()
    base = boxes[0] if boxes else os.path.expanduser("~")
    return os.path.join(base, "Research Projects")
