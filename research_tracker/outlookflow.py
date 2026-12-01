"""Your time entries into a New Outlook calendar, sending only what changed (with a Power Automate flow).

The app writes `_Time for Outlook.json` in your first project folder with three lists:

* create: entries not yet in Outlook (only ones from the last 60 days; older ones stay as they are);
* update: entries changed since they were sent, with their Outlook event id;
* delete: Outlook events whose entry was deleted in Research Tracker.

A flow runs twice a day, does exactly that, and leaves a small receipt per event in `_Outlook ids/`
(the Outlook event id it created or updated, or that it deleted one). The app reads the receipts,
remembers which event belongs to which entry (in ~/.research-tracker/outlook-flow.json), deletes
them, and from then on asks only for further changes. Nothing to do -> empty lists -> the flow
finishes in seconds.
"""
import hashlib
import json
import os
from datetime import date, datetime, timedelta

from . import timecal
from .store import write_atomic

FILE = "_Time for Outlook.json"
RECEIPTS = "_Outlook ids"
STATE = os.path.join(os.path.expanduser("~"), ".research-tracker", "outlook-flow.json")
NEW_DAYS = 60  # entries older than this that were never sent aren't sent now


def load_state(path=None):
    try:
        with open(path or STATE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.setdefault("events", {})  # entry id -> {"id": outlook event id, "sig": what was sent}
    return data


def save_state(state, path=None):
    path = path or STATE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def event_for(entry, title):
    """The event as the flow creates it: local times (the flow sets the time zone)."""
    hours = entry.get("hours")
    activity = entry.get("activity") or "Work"
    subject = f"{title}: {activity}" + (f" ({timecal._fmt_hours(hours)} h)" if hours else "")
    body = (entry.get("text") or "") + f"\nLogged in Research Tracker ({entry.get('source') or 'manual'})"
    start, end = entry.get("start"), entry.get("end")
    if start:
        s = datetime.fromisoformat(f"{entry['date']}T{start}:00")
        e = datetime.fromisoformat(f"{entry['date']}T{end}:00") if end else s
        if e <= s:
            e = s + timedelta(minutes=max(1, round((hours or 0) * 60)))
    else:  # no times: a block for the hours from 9:00, so it's visible on the day
        s = datetime.fromisoformat(f"{entry['date']}T09:00:00")
        e = s + timedelta(minutes=max(15, round((hours or 0.25) * 60)))
    ev = {"key": entry["id"], "subject": subject, "body": body,
          "start": s.strftime("%Y-%m-%dT%H:%M:%S"), "end": e.strftime("%Y-%m-%dT%H:%M:%S")}
    ev["sig"] = hashlib.sha1(json.dumps([ev["subject"], ev["body"], ev["start"], ev["end"]]).encode()).hexdigest()[:12]
    return ev


def all_entries(store):
    """{entry id: (entry, project title)} for every time entry, any age."""
    out = {}
    for proj in store.projects():
        for t in store.items(proj, "timeline"):
            if not t["auto"] and t.get("kind") == "work":
                out[t["id"]] = (t, proj["title"])
    return out


def batch(store, state, today=None):
    """What the flow should do next: {"create": [...], "update": [...], "delete": [...]}."""
    today = today or date.today()
    cutoff = (today - timedelta(days=NEW_DAYS)).isoformat()
    sent = state["events"]
    entries = all_entries(store)
    create, update, delete = [], [], []
    for eid, (entry, title) in sorted(entries.items(), key=lambda x: (x[1][0]["date"], x[1][0].get("start") or "", x[0])):
        ev = event_for(entry, title)
        if eid in sent:
            if sent[eid]["sig"] != ev["sig"]:
                update.append({**ev, "event_id": sent[eid]["id"]})
        elif entry["date"] >= cutoff:
            create.append(ev)
    for eid, rec in sorted(sent.items()):
        if eid not in entries:
            delete.append({"key": eid, "event_id": rec["id"]})
    return {"create": create, "update": update, "delete": delete}


def read_receipts(store, state):
    """Take in what the flow did (files in _Outlook ids/), then remove the files. Returns how many."""
    folder = os.path.join(store.roots[0], RECEIPTS)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return 0
    n = 0
    for name in names:
        path = os.path.join(folder, name)
        if name.startswith(".") or not os.path.isfile(path):
            continue
        key, _, rest = name.partition("~")
        kind = os.path.splitext(name)[1].lower()
        try:
            with open(path, encoding="utf-8-sig") as f:
                content = f.read().strip()
        except OSError:
            continue
        if kind == ".deleted":
            state["events"].pop(key, None)
        elif kind == ".txt" and "|" in content:
            event_id, sig = content.rsplit("|", 1)
            if event_id.strip():
                state["events"][key] = {"id": event_id.strip(), "sig": sig.strip()}
        else:
            continue
        try:
            os.remove(path)
        except OSError:
            pass
        n += 1
    return n


def sync(store, state_path=None, today=None):
    """Read the flow's receipts and write the next set of changes. Returns the batch (or None)."""
    if not store or not store.roots or not store.projects():
        return None  # can't see the projects: never ask the flow to delete everything
    state = load_state(state_path)
    got = read_receipts(store, state)
    todo = batch(store, state, today)
    path = os.path.join(store.roots[0], FILE)
    text = json.dumps(todo, ensure_ascii=False, indent=1)
    try:
        with open(path, encoding="utf-8") as f:
            same = f.read() == text
    except OSError:
        same = False
    if not same:
        write_atomic(path, text)
    os.makedirs(os.path.join(store.roots[0], RECEIPTS), exist_ok=True)
    if got or not same:
        save_state(state, state_path)
    return todo
