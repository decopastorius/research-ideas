"""The running timer, shared by the phone, the desktop page and the menu bar icon.

It lives in `_Running timer.json` in the first project folder (Dropbox), so a timer started on
one device can be seen, changed and stopped on another. Stopping it records a time entry.
The phone app (mobile/app.js) reads and writes the same file and format.
"""
import json
import os
from datetime import datetime, timezone

from . import timecal
from .store import write_atomic

FILE = "_Running timer.json"


def _path(store):
    return os.path.join(store.roots[0], FILE) if store.roots else None


def load(store):
    path = _path(store)
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        return state if state.get("key") and state.get("started") else None
    except (OSError, ValueError, TypeError):
        return None


def _save(store, state):
    write_atomic(_path(store), json.dumps(state, ensure_ascii=False, indent=1))


def started_local(state):
    """When the timer started, in this computer's local time (naive datetime)."""
    t = datetime.fromisoformat(state["started"].replace("Z", "+00:00"))
    return (t.astimezone() if t.tzinfo else t).replace(tzinfo=None)


def elapsed_minutes(state, now=None):
    return max(0, int(((now or datetime.now()) - started_local(state)).total_seconds() // 60))


def start(store, proj, activity="", note="", now=None):
    if load(store):
        raise ValueError("A timer is already running. Stop it first.")
    started = (now or datetime.now()).astimezone().astimezone(timezone.utc)
    state = {"key": proj["key"], "title": proj["title"], "activity": activity, "note": note,
             "started": started.strftime("%Y-%m-%dT%H:%M:%S.000Z")}
    _save(store, state)
    return state


def change(store, **changes):
    state = load(store)
    if state:
        state.update({k: v for k, v in changes.items() if k in ("activity", "note")})
        _save(store, state)
    return state


def stop(store, now=None):
    """Record the running timer as a time entry and clear it. Returns (project, entry id) or None."""
    state = load(store)
    if not state:
        return None
    proj = store.project(state["key"])
    os.remove(_path(store))
    if proj is None:
        return None
    started = started_local(state)
    ended = now or datetime.now()
    minutes = max(1, round((ended - started).total_seconds() / 60))
    entry_id = store.save_item(proj, "timeline", {
        "date": started.date().isoformat(), "kind": "work", "by": store.user,
        "hours": round(minutes / 60, 2), "auto": False, "activity": state.get("activity", ""),
        "start": started.strftime("%H:%M"), "end": ended.strftime("%H:%M") if ended.date() == started.date() else "",
        "source": "timer", "text": state.get("note") or f"{state.get('activity') or 'Work'} (timer)",
    })
    try:
        timecal.write_feed(store)
    except OSError:
        pass
    return proj, entry_id
