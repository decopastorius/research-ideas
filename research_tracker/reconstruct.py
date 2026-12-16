"""Reconstruct earlier work on a project from records with real dates (run once, re-run any time).

Sources, for the period you choose (by default from 1 January, or the project's start if later,
until the app began watching the project):

* commits in the project's git repositories (including the one 04_code links to);
* Dropbox's version history: every saved version of every file in the project folder (Dropbox
  keeps them for 180 days on most paid plans, longer on some), read with the Mac app's own Dropbox
  access (dropboxapi.py).

The saves and commits are grouped into work sessions like live file activity. A session covered by
one of your time entries adds a "Files (from file history): ..." line to it; any other session gets
a time entry marked "reconstructed from file history", with the activity suggested from the
folders. Running it again first removes the reconstructed entries you haven't edited, then rebuilds,
so it can be redone after adding a folder or choosing other dates. Only names and times are read.
"""
import json
import os
import subprocess
import threading
from datetime import date, datetime

from . import activity, autolog, overlap
from .store import write_atomic

SOURCE = "reconstructed"
STATE = "reconstructed.json"  # in the project's activity folder
LINE = "Files (from file history): "
_running = set()


def _state_path(proj):
    return os.path.join(proj["path"], activity.FOLDER, STATE)


def load_state(proj):
    try:
        with open(_state_path(proj), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(proj, state):
    os.makedirs(os.path.dirname(_state_path(proj)), exist_ok=True)
    write_atomic(_state_path(proj), json.dumps(state, indent=1, sort_keys=True))


def default_period(proj, today=None):
    """(from, to) dates: 1 January (or the project's start, if later) until the app began watching it."""
    today = today or date.today()
    start = date(today.year, 1, 1)
    if proj.get("started"):
        try:
            start = max(start, date.fromisoformat(proj["started"][:10]))
        except ValueError:
            pass
    watched = [e["t"][:10] for e in activity.read_events(proj, "2000-01-01") if e.get("kind") == "file"]
    end = date.fromisoformat(min(watched)) if watched else today
    return start, max(start, end)


def commits_between(repo_path, since, until):
    try:
        r = subprocess.run(["git", "-C", repo_path, "log", "--all", f"--since={since}T00:00:00", f"--until={until}T00:00:00",
                            "--format=%h%x1f%aI%x1f%s"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in r.stdout.splitlines() if r.returncode == 0 else []:
        parts = line.split("\x1f")
        if len(parts) == 3:
            try:
                when = datetime.fromisoformat(parts[1]).astimezone().replace(tzinfo=None)
            except ValueError:
                continue
            out.append((when, parts[0], parts[2]))
    return out


def _skip(rel):
    parts = rel.split("/")
    if parts[0].lower() in activity.APP_DIRS or any(p.startswith(".") for p in parts):
        return True
    return activity._skip_file(parts[-1]) or any(p.lower() == activity.GENERATED for p in parts)


def collect(proj, since, until, client=None, dropbox_path=""):
    """Dated events (saves from Dropbox's version history, and commits) between since and until."""
    lo = datetime.combine(since, datetime.min.time())
    hi = datetime.combine(until, datetime.min.time())
    events = []
    for repo in activity.find_repos(proj["path"]):
        for when, short, subject in commits_between(os.path.join(proj["path"], repo), since, until):
            if lo <= when < hi:
                events.append({"t": when.isoformat(timespec="seconds"), "kind": "commit", "repo": repo, "hash": short,
                               "msg": subject})
    if client and dropbox_path:
        base = dropbox_path.rstrip("/")
        for path, modified in client.list_files(base):
            rel = path[len(base) + 1:] if path.lower().startswith(base.lower() + "/") else ""
            if not rel or _skip(rel) or (modified and modified < lo):
                continue  # last saved before the period: no versions in it
            for t in client.revisions(path):
                if lo <= t < hi:
                    events.append({"t": t.isoformat(timespec="seconds"), "kind": "file", "path": rel})
    return sorted(events, key=lambda e: e["t"])


def _is_auto(t):
    return t.get("source") in ("email", autolog.SOURCE, SOURCE) and not (t.get("history") or "").strip()


def _line(files, commits):
    line = autolog.files_line(files, commits)
    return line.replace(autolog.LINE, LINE) if line else ""


def run(store, proj, since, until, client=None, dropbox_path="", now=None):
    """Rebuild the reconstructed record for one project. Returns a summary dict (also kept in its state)."""
    now = now or datetime.now()
    state = load_state(proj)
    # 1. Undo the previous reconstruction (what you haven't edited).
    by_id = {t["id"]: t for t in store.items(proj, "timeline")}
    for iid in state.get("entries", []):
        t = by_id.get(iid)
        if t and _is_auto(t) and t.get("source") == SOURCE:
            store.delete_item(t)
    for iid in state.get("noted", []):
        t = by_id.get(iid)
        if t and LINE in (t.get("text") or ""):
            text = "\n".join(l for l in t["text"].splitlines() if not l.startswith(LINE))
            store.save_item(proj, "timeline", {"text": text}, existing=t)

    # 2. Sessions from the dated records.
    events = collect(proj, since, until, client, dropbox_path)
    sessions = activity.build_sessions(events)
    entries = store.items(proj, "timeline")
    yours = [t for t in entries if not t["auto"] and t.get("kind") == "work" and not _is_auto(t)]
    made, noted = [], set()
    for s in sessions:
        covering = [t for t in yours if activity.covered(s, [t])]
        if covering:
            noted.update(t["id"] for t in covering)
            continue
        start, end = autolog._times(s, yours)
        text = (activity.describe(s) + "\n" + _line(s["files"], s["commits"]) +
                f"\n(reconstructed from file history on {now:%Y-%m-%d}; check the times and activity)")
        from . import classify, learning
        act, why = classify.suggest_for_session(s, events, learning.load(store, proj), proj)
        made.append(store.log(proj, text, kind="work", auto=False, when=start.date().isoformat(),
                              hours=round((end - start).total_seconds() / 3600, 2), start=start.strftime("%H:%M"),
                              end=end.strftime("%H:%M"), source=SOURCE, activity=act, activity_by="auto",
                              activity_why=why))
    # 3. Your entries in the period: the files behind them, in their description.
    for t in store.items(proj, "timeline"):
        if t["id"] in noted:
            ev = activity.evidence_for(t, sessions)
            line = _line(ev["files"], ev["commits"])
            if line:
                lines = [l for l in (t.get("text") or "").splitlines() if not l.startswith(LINE)]
                history = (t.get("history") or "").strip()
                history = (history + "\n" if history else "") + \
                    f"{now:%Y-%m-%d %H:%M} by Research Tracker: listed the files worked on (from file history)"
                store.save_item(proj, "timeline", {"text": "\n".join(lines + [line]), "history": history}, existing=t)
    overlap.reconcile(store, proj, now)
    summary = {"at": now.isoformat(timespec="seconds"), "since": since.isoformat(), "until": until.isoformat(),
               "saves": sum(1 for e in events if e["kind"] == "file"), "commits": sum(1 for e in events if e["kind"] == "commit"),
               "sessions": len(sessions), "entries": len(made), "noted": len(noted), "dropbox": bool(client), "error": ""}
    _save(proj, {"entries": made, "noted": sorted(noted), "last": summary})
    return summary


def run_in_background(store, proj, since, until, make_client, dropbox_path):
    """Start a run in a thread (Dropbox's history can take a few minutes). False if one is already running."""
    if proj["path"] in _running:
        return False
    _running.add(proj["path"])

    def work():
        try:
            client = make_client() if make_client else None
            run(store, proj, since, until, client, dropbox_path)
        except Exception as e:  # keep the reason for the page
            state = load_state(proj)
            state["last"] = {"at": datetime.now().isoformat(timespec="seconds"), "error": str(e),
                             "since": since.isoformat(), "until": until.isoformat()}
            _save(proj, state)
        finally:
            _running.discard(proj["path"])

    threading.Thread(target=work, name="reconstruct", daemon=True).start()
    return True


def running(proj):
    return proj["path"] in _running


_queue = {"todo": [], "done": 0, "total": 0, "running": False}


def run_all_in_background(store, projects, make_client, dropbox_path_of, rebuild=False):
    """Reconstruct several projects one after another in one background thread (each with its default period).
    Projects reconstructed before are skipped unless `rebuild`. Returns how many were queued."""
    todo = [p for p in projects if rebuild or not load_state(p).get("last")]
    if _queue["running"] or not todo:
        return 0
    _queue.update(todo=[p["title"] for p in todo], done=0, total=len(todo), running=True)

    def work():
        try:
            client = make_client() if make_client else None
            for proj in todo:
                _running.add(proj["path"])
                since, until = default_period(proj)
                try:
                    run(store, proj, since, until, client, dropbox_path_of(proj["path"]))
                except Exception as e:
                    _save(proj, {**load_state(proj), "last": {"at": datetime.now().isoformat(timespec="seconds"),
                                                             "error": str(e), "since": since.isoformat(),
                                                             "until": until.isoformat()}})
                finally:
                    _running.discard(proj["path"])
                    _queue["done"] += 1
        finally:
            _queue["running"] = False

    threading.Thread(target=work, name="reconstruct-all", daemon=True).start()
    return len(todo)


def queue_status():
    return dict(_queue)


# --------------------------------------------------------------------------- filling gaps in live tracking

def fill_in_project(proj, since, until, client, dropbox_path):
    """Add the saves Dropbox's version history has between since and until (datetimes) that the activity log
    lacks: while this computer was off or asleep, or made on another computer. Returns how many were added."""
    if not client or not dropbox_path:
        return 0
    have = [(e["path"], datetime.fromisoformat(e["t"])) for e in activity.read_events(proj, since.date().isoformat())
            if e.get("kind") == "file"]
    base = dropbox_path.rstrip("/")
    new = []
    for path, modified in client.list_files(base):
        rel = path[len(base) + 1:] if path.lower().startswith(base.lower() + "/") else ""
        if not rel or _skip(rel) or (modified and modified < since):
            continue
        for t in client.revisions(path):
            if since <= t < until and not any(p == rel and abs((t - x).total_seconds()) < 90 for p, x in have):
                new.append({"t": t.isoformat(timespec="seconds"), "kind": "file", "path": rel, "from_history": True})
                have.append((rel, t))
    if new:
        activity.append_events(proj, sorted(new, key=lambda e: e["t"]))
        activity.write_sessions(proj)
    return len(new)


def fill_in(store, since, until):
    """Fill gaps for every current project (needs the Mac app's Dropbox access; silently does nothing without)."""
    from . import dropboxapi
    if not dropboxapi.connected():
        return 0
    try:
        client = dropboxapi.Client()
    except dropboxapi.DropboxError:
        return 0
    n = 0
    for proj in store.projects():
        if proj["writable"] and proj["status"] not in activity.OLD_STAGES:
            try:
                n += fill_in_project(proj, since, until, client, dropboxapi.dropbox_path(proj["path"]))
            except Exception:  # Dropbox unreachable etc.: try again next time
                continue
    return n
