"""Emails logged by a Power Automate flow (works with New Outlook).

A flow in Power Automate watches a project's Outlook folder. When you move an email there, it writes
a small text file into the project's `Log email` folder in Dropbox:

    subject: Liver labs in CLIF
    from: Maria Silva <maria@x.org>
    to: Andre Amaral <andre@sb.ca>; Joe <joe@x.org>
    cc:
    received: 2026-12-01T14:05:00Z
    message-id: <abc@x.org>
    moved: 2026-12-01T16:30:12Z

(only those lines, never the message text). The desktop app reads these files, adds a 15-minute time
entry starting when the email was received (emails of one conversation within 15 minutes share one
entry; the move time is used only if an email has no date), adds the email to the
project's conversations, and deletes the file. Files a flow writes to another synced folder (e.g. in
OneDrive) work too, if they also have a line `project: <project folder name>`; set that folder in
Settings.
"""
import os
import re
from datetime import datetime, timedelta, timezone

from . import mailimport, outlookmail

FOLDER = "Log email"
EXTS = (".txt", ".md", ".csv", "")
BACKFILL_DAYS = 7  # the first list from a scheduled flow: older emails join the conversations without time entries
FIELDS = ("project", "subject", "from", "to", "cc", "received", "message-id", "moved")


def parse(text):
    """{field: value} from the "name: value" lines a flow writes."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z-]+)\s*:\s*(.*?)\s*$", line)
        if m and m.group(1).lower() in FIELDS and m.group(1).lower() not in out:
            out[m.group(1).lower()] = m.group(2)
    return out


def _time(value):
    """ISO time from Power Automate (UTC, "Z" or offset) -> local time on this computer."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00")[:32])
    except ValueError:
        m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", value)
        if not m:
            return None
        t = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc)
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def _people(text):
    from email.utils import getaddresses
    out = []
    for name, addr in getaddresses([(text or "").replace(";", ",")]):
        name, addr = name.strip().strip('"'), addr.strip().lower()
        if "@" not in addr and not name:
            name, addr = addr, ""
        if name or addr:
            out.append((name, addr))
    return out


def _files(folder):
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if not n.startswith((".", "~")) and os.path.splitext(n)[1].lower() in EXTS
            and os.path.isfile(os.path.join(folder, n))]


def _settled(path, now):
    try:
        return now - os.path.getmtime(path) >= 5  # Dropbox may still be writing it
    except OSError:
        return False


def read(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return parse(f.read())


def read_all(path):
    """The emails a file describes: one ("name: value" lines) or a list (a CSV table from a scheduled flow)."""
    if path.lower().endswith(".csv"):
        import csv
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
            rows = list(csv.DictReader(f))
        return [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()} for row in rows]
    return [read(path)]


def log_files(store, proj, files, now=None):
    """Log the emails described by `files` in project `proj`, then delete the files. Returns (emails, entries)."""
    now_ts = datetime.now().timestamp()  # real time: is a file still being synced?
    msgs, done, listed = [], [], False
    for path in files:
        if not _settled(path, now_ts):
            continue
        try:
            found = read_all(path)
        except (OSError, ValueError):
            continue
        done.append(path)
        listed = listed or path.lower().endswith(".csv")
        for d in found:
            if not d.get("subject") and not d.get("from"):
                continue  # not one of ours: record nothing
            moved = _time(d.get("moved")) or datetime.fromtimestamp(os.path.getmtime(path))
            rec = mailimport._record(d.get("message-id", ""), _time(d.get("received")) or moved, d.get("subject", ""),
                                     _people(d.get("from")), _people(d.get("to")), _people(d.get("cc")))
            msgs.append(rec)  # dated when received (the move time only if the email has no date)
    when = now or datetime.now()
    first_list = listed and not mailimport.flag(proj, "listed")
    new = mailimport.record_messages(store, proj, msgs)
    emails = sum(len(v) for v in new.values())
    if first_list:
        # A scheduled flow's first list holds every email already in the folder: they join the project's
        # conversations, but only recent ones get time entries (the rest weren't just filed).
        cutoff = when - timedelta(days=BACKFILL_DAYS)
        new = {k: [m for m in v if (m["when"] or when) >= cutoff] for k, v in new.items()}
        new = {k: v for k, v in new.items() if v}
        mailimport.flag(proj, "listed", True)
    entries = outlookmail.log_entries(store, proj, new, when)
    for path in done:
        try:
            os.remove(path)
        except OSError:
            pass
    return emails, entries


def scan(store, extra_folder="", now=None):
    """Read every project's Log email folder (and the optional shared folder). Returns (emails, entries)."""
    emails = entries = 0
    projects = {p["key"]: p for p in store.projects() if p["writable"]}
    for proj in projects.values():
        folder = os.path.join(proj["path"], FOLDER)
        if proj["status"] in outlookmail.ACTIVE and not os.path.isdir(folder):
            try:
                os.makedirs(folder)  # ready for a flow to write into
            except OSError:
                pass
        files = _files(folder)
        if files:
            e, n = log_files(store, proj, files, now)
            emails, entries = emails + e, entries + n
    extra = os.path.expanduser((extra_folder or "").strip())
    if extra and os.path.isdir(extra):
        by_project = {}
        for path in _files(extra):
            try:
                rows = read_all(path)
                key = (rows[0] if rows else {}).get("project", "").strip()
            except OSError:
                continue
            if key in projects:
                by_project.setdefault(key, []).append(path)
        for key, files in by_project.items():
            e, n = log_files(store, projects[key], files, now)
            emails, entries = emails + e, entries + n
    return emails, entries
