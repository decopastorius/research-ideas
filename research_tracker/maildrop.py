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

(only those lines; a scheduled flow writes the same as a CSV table, optionally with a "preview" column,
the first lines of the text, used to suggest a topic and never kept). The desktop app reads these files,
gives every email in the folder a 15-minute time entry starting when it was received (emails of one
conversation within 15 minutes share one entry; old emails included, each only once), suggests its
topic and SR&ED activity (emailclass.py), adds the email to the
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
    msgs, done = [], []
    for path in files:
        if not _settled(path, now_ts):
            continue
        try:
            found = read_all(path)
        except (OSError, ValueError):
            continue
        done.append(path)
        for d in found:
            if not d.get("subject") and not d.get("from"):
                continue  # not one of ours: record nothing
            moved = _time(d.get("moved")) or datetime.fromtimestamp(os.path.getmtime(path))
            rec = mailimport._record(d.get("message-id", ""), _time(d.get("received")) or moved, d.get("subject", ""),
                                     _people(d.get("from")), _people(d.get("to")), _people(d.get("cc")))
            rec["preview"] = d.get("preview", "")  # first lines of the text, if the flow sends them: used, never kept
            msgs.append(rec)  # dated when received (the move time only if the email has no date)
    when = now or datetime.now()
    new = mailimport.record_messages(store, proj, msgs)
    emails = sum(len(v) for v in new.values())
    entries = log_untimed(store, proj, msgs, when)
    for path in done:
        try:
            os.remove(path)
        except OSError:
            pass
    return emails, entries


def _email_windows(store, proj):
    """(start, end) of the email time entries already in the project."""
    out = []
    for t in store.items(proj, "timeline"):
        if t.get("source") == "email" and t.get("start") and t.get("end"):
            try:
                out.append((datetime.fromisoformat(f"{t['date']}T{t['start']}"), datetime.fromisoformat(f"{t['date']}T{t['end']}")))
            except ValueError:
                pass
    return out


def log_untimed(store, proj, msgs, now):
    """Every email in the folder is SR&ED correspondence: give each one that has no time entry yet an entry,
    at the time it was received (old emails included). Returns the number of entries made."""
    timed = set(mailimport.flag(proj, "timed") or [])
    windows = _email_windows(store, proj)
    need, seen = {}, set()
    for m in msgs:
        if m["id"] in timed or m["id"] in seen:
            continue
        seen.add(m["id"])
        t = (m["when"] or now).replace(second=0, microsecond=0)
        if any(a <= t <= b for a, b in windows):
            timed.add(m["id"])  # already covered by an entry made earlier
            continue
        need.setdefault(mailimport.thread_key(m["subject"]), []).append(m)
    made = outlookmail.log_entries(store, proj, need, now)
    timed |= {m["id"] for group in need.values() for m in group}
    if timed:
        mailimport.flag(proj, "timed", sorted(timed)[-50000:])
    return made


def redo_entries(store, proj):
    """Remove the email time entries you haven't changed, so the flow's next list recreates them (with the
    current topic rules). Entries you edited are kept. Returns (removed, kept)."""
    removed = kept = 0
    for t in store.items(proj, "timeline"):
        if t.get("source") != "email" or t.get("kind") != "work":
            continue
        if (t.get("history") or "").strip():
            kept += 1
            continue
        store.delete_item(t)
        removed += 1
    mailimport.flag(proj, "timed", [])
    if removed:
        store.log(proj, f"Removed {removed} email time entr{'y' if removed == 1 else 'ies'} to recreate them from the "
                        "Outlook folder", "milestone")
    return removed, kept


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
