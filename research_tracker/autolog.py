"""Work on project files becomes part of the time record, automatically.

Once a work session (saves, Office documents opened, commits) has been quiet for 30 minutes:

* if one of your time entries covers it, the files and commits are written into that entry's
  description, as one line "Files (from file activity): ..." (noted in its change history);
* if none does, a time entry is made for it: from when an Office document was opened, or else 15
  minutes before the first save (a save ends a stretch of work), to the last save; at least 15
  minutes. The activity is suggested from where the files are; it grows if the session does.
  If you delete such an entry it isn't made again; edit it as you like (edited, it's yours).

Like email entries, these automatic entries never overlap yours: overlap.py folds them into your
entry when you record time that covers them.
"""
import json
import os
from datetime import datetime, timedelta

from . import activity
from .entities import NON_SRED
from .store import write_atomic

SOURCE = "files"
MIN_MINUTES = 15
DAYS = 14
STATE = "auto-entries.json"  # in the project's activity folder: session id -> entry id
LINE = "Files (from file activity): "

# Where a file is -> the CRA activity work on it usually is (first match wins).
FOLDER_ACTIVITY = [
    ("01_protocol", "Study Design"), ("02_literature", "Study Design"), ("03_synthetic_data", "Data Collection"),
    ("04_code", "Data Analysis"), ("05_sandbox", "Experimentation"), ("06_results", "Preliminary Results"),
    ("07_sred", NON_SRED), ("08_admin", NON_SRED),
]
KEYWORDS = [
    (("manuscript", "draft", "paper", "submission", "abstract", "poster", "slides"), NON_SRED),
    (("protocol", "sap", "brief", "design", "decision_log", "literature"), "Study Design"),
    ((".py", ".r", ".ipynb", ".sql", ".do", ".sas", "analysis", "model"), "Data Analysis"),
    (("result", "table", "figure", "output"), "Preliminary Results"),
    (("data", "extract", "cohort", ".csv", ".parquet"), "Data Collection"),
]


def suggest_activity(session):
    votes = {}
    for f in session["files"]:
        path = f["path"].lower()
        act = next((a for folder, a in FOLDER_ACTIVITY if path.startswith(folder)), None)
        if act is None:
            act = next((a for words, a in KEYWORDS if any(w in path for w in words)), "Study Design")
        votes[act] = votes.get(act, 0) + 1
    for _ in session["commits"]:
        votes["Data Analysis"] = votes.get("Data Analysis", 0) + 1
    if not votes:
        return "Study Design"
    return max(votes.items(), key=lambda kv: (kv[1], kv[0] != NON_SRED))[0]


def files_line(files, commits):
    """One line describing the work: created / changed / opened files, and commits."""
    groups = {"created": [], "changed": [], "opened": []}
    for f in files:
        kind = "created" if f.get("new") else "opened" if f.get("opened") else "changed"
        groups[kind].append(f["path"])
    parts = [f"{k} " + ", ".join(v) for k, v in groups.items() if v]
    if commits:
        parts.append("commits " + "; ".join(f"{c['hash']} {c['msg']}" for c in commits))
    return LINE + "; ".join(parts) if parts else ""


def _with_line(text, line):
    lines = [l for l in (text or "").splitlines() if not l.startswith(LINE)]
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines + [line]) if line else "\n".join(lines)


def _state_path(proj):
    return os.path.join(proj["path"], activity.FOLDER, STATE)


def _load(proj):
    try:
        with open(_state_path(proj), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(proj, state):
    os.makedirs(os.path.dirname(_state_path(proj)), exist_ok=True)
    write_atomic(_state_path(proj), json.dumps(state, indent=1, sort_keys=True))


def _is_auto(t):
    return t.get("source") in ("email", SOURCE, "reconstructed") and not (t.get("history") or "").strip()


def _times(session, yours=()):
    """(start, end) of the work: from when a document was opened, or else a little before the first save
    (a save ends a stretch of work), to the last save. Never reaching back into an entry of yours."""
    first = datetime.fromisoformat(session["start"]).replace(second=0, microsecond=0)
    end = datetime.fromisoformat(session["end"]).replace(second=0, microsecond=0)
    opened = [datetime.fromisoformat(f.get("opened_at") or f["t"]).replace(second=0, microsecond=0)
              for f in session["files"] if f.get("opened_at") or f.get("opened")]
    if opened and min(opened) <= first:
        start = min(opened)
    else:
        start = first - timedelta(minutes=MIN_MINUTES)
    for t in yours:  # an entry of yours that ended just before: start after it
        win = activity.entry_window(t)
        if win and win[0] < first and start < win[1] <= first:
            start = win[1]
    start = max(start, first.replace(hour=0, minute=0))
    if end - start < timedelta(minutes=MIN_MINUTES):
        end = min(start + timedelta(minutes=MIN_MINUTES), start.replace(hour=23, minute=59))
    return start, end


def apply(store, proj, now=None):
    """Bring the time record in line with recent file activity. Returns (entries made or grown, entries noted)."""
    now = now or datetime.now()
    since = (now - timedelta(days=DAYS)).isoformat()
    quiet = now - timedelta(minutes=activity.PROMPT_AFTER_MINUTES)
    sessions = [s for s in activity.load_sessions(proj)
                if s["end"] >= since and datetime.fromisoformat(s["end"]) <= quiet]
    if not sessions:
        return 0, 0
    state = _load(proj)
    gone = activity.dismissed(proj)
    entries = store.items(proj, "timeline")
    by_id = {t["id"]: t for t in entries}
    yours = [t for t in entries if not t["auto"] and t.get("kind") == "work" and not _is_auto(t)]
    made = noted = 0

    # 1. Sessions no entry of yours covers: an entry of their own.
    for s in sessions:
        if s["id"] in gone or activity.covered(s, yours):
            continue
        start, end = _times(s, yours)
        text = activity.describe(s) + "\n" + files_line(s["files"], s["commits"])
        text += "\n(recorded automatically from file activity; check the activity)"
        hours = round((end - start).total_seconds() / 3600, 2)
        known = state.get(s["id"])
        if known:
            t = by_id.get(known)
            if not t or not _is_auto(t):
                continue  # deleted (don't make it again) or edited by you (yours now)
            values = {"start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "hours": hours, "text": text}
            if any(str(t.get(k)) != str(v) for k, v in values.items()):
                store.save_item(proj, "timeline", values, existing=t)
                made += 1
            continue
        from . import classify, learning
        act, why = classify.suggest_for_session(s, learned=learning.load(store, proj), proj=proj)
        iid = store.log(proj, text, kind="work", auto=False, when=start.date().isoformat(), hours=hours,
                        start=start.strftime("%H:%M"), end=end.strftime("%H:%M"), source=SOURCE,
                        activity=act, activity_by="auto", activity_why=why)
        state[s["id"]] = iid
        made += 1

    # 2. Your entries: the files and commits behind them, in their description.
    for t in yours:
        if t["date"] < since[:10]:
            continue
        win = activity.entry_window(t)
        if not win or win[1] > quiet:
            continue  # still going: wait until it's done
        ev = activity.evidence_for(t, sessions)
        line = files_line(ev["files"], ev["commits"])
        new_text = _with_line(t.get("text"), line)
        if line and new_text != (t.get("text") or ""):
            stamp = f"{now:%Y-%m-%d %H:%M} by Research Tracker: listed the files worked on"
            history = (t.get("history") or "").strip()
            history = (history + "\n" if history else "") + stamp
            store.save_item(proj, "timeline", {"text": new_text, "history": history}, existing=t)
            noted += 1
    if made:
        _save(proj, state)
    return made, noted
