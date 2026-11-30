"""The day's work, as recorded, written into the project's lab notebook.

For each day with time entries or file activity, the desktop app keeps

    07_SRED_documentation/records/lab_notebook/YYYY-MM-DD_work-log.md

(or `Reading notes/` in projects without that folder): every time entry of the day with its
activity, hours and description, and the files created, changed or opened and the commits made
during it, plus work that has no time entry yet. It's a contemporaneous record (CRA T661 lines
271 and 273) built from the timeline and the activity log, and it's rewritten as entries are added
or corrected, so write your own thoughts in your own lab-notebook entry, not in this file.
"""
import os
from datetime import date, timedelta

from . import activity, pdfnotes
from .entities import NON_SRED

DAYS = 7  # days kept up to date (older logs stay as they were)


def _link(folder, proj, rel):
    target = os.path.relpath(os.path.join(proj["path"], rel), folder).replace(os.sep, "/")
    return f"[{rel}](<{target}>)"


def _files(folder, proj, files):
    groups = {"Created": [], "Changed": [], "Opened": []}
    for f in files:
        kind = "Created" if f.get("new") else "Opened" if f.get("opened") else "Changed"
        groups[kind].append(f"{_link(folder, proj, f['path'])} ({f['t'][11:16]})")
    return [f"- {k}: " + ", ".join(v) for k, v in groups.items() if v]


def _commits(commits):
    return [f"- Commit `{c['hash']}` ({c['t'][11:16]}, {c['repo']}): {c['msg']}" for c in commits]


def render(proj, day, entries, sessions, folder):
    """Markdown for one day, or "" if there's nothing to record."""
    work = sorted((e for e in entries if not e["auto"] and e.get("kind") == "work" and e["date"] == day),
                  key=lambda e: (e.get("start") or "", e["id"]))
    day_sessions = [s for s in sessions if s["date"] == day]
    loose = [s for s in day_sessions if not activity.covered(s, work)]
    if not work and not loose:
        return ""
    lines = [f"# {day} — Work log", "",
             "*Written by Research Tracker from this project's time entries and file activity, and rewritten when "
             "they change: don't edit this file. Write your own notes in your lab-notebook entry.*", ""]
    total = sum(e["hours"] or 0 for e in work)
    if work:
        lines += [f"**Time recorded:** {total:g} h in {len(work)} entr{'y' if len(work) == 1 else 'ies'}.", ""]
    for e in work:
        when = f"{e['start']}–{e['end']}" if e.get("start") and e.get("end") else (e.get("start") or "No times")
        act = e.get("activity") or "Activity not chosen yet"
        if act == NON_SRED:
            act = "Not SR&ED"
        hours = f", {e['hours']:g} h" if e.get("hours") else ""
        lines.append(f"## {when} · {act}{hours}")
        lines += ["", (e.get("text") or "").strip() or "*(no description)*", ""]
        ev = activity.evidence_for(e, day_sessions)
        detail = _files(folder, proj, ev["files"]) + _commits(ev["commits"])
        if e.get("source") and e["source"] != "manual":
            detail.append(f"- Recorded by: {e['source']}")
        lines += detail + ([""] if detail else [])
    if loose:
        lines += ["## Work without a time entry", "",
                  "*Activity with no time entry covering it. Log it (or dismiss it) in Research Tracker.*", ""]
        for s in loose:
            lines.append(f"### {s['start'][11:16]}–{s['end'][11:16]}")
            lines += _files(folder, proj, s["files"]) + _commits(s["commits"]) + [""]
    notes = os.path.join(folder, f"{day}_reading-notes.md")
    if os.path.exists(notes):
        lines += [f"Reading notes for the day: [{day}_reading-notes.md](<{day}_reading-notes.md>)", ""]
    return "\n".join(lines).rstrip() + "\n"


def write_day(store, proj, day, entries=None, sessions=None):
    """Write (or update) one day's work log. Returns its path, or None if there was nothing to write."""
    folder = pdfnotes.notebook_folder(proj)
    entries = entries if entries is not None else store.items(proj, "timeline")
    sessions = sessions if sessions is not None else activity.load_sessions(proj)
    text = render(proj, day, entries, sessions, folder)
    if not text:
        return None
    path = os.path.join(folder, f"{day}_work-log.md")
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return path
    except OSError:
        pass
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def write_recent(store, proj, today=None):
    """Keep the work logs of the last few days current."""
    today = today or date.today()
    entries = store.items(proj, "timeline")
    sessions = activity.load_sessions(proj)
    written = []
    for i in range(DAYS):
        p = write_day(store, proj, (today - timedelta(days=i)).isoformat(), entries, sessions)
        if p:
            written.append(p)
    return written
