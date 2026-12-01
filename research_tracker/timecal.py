"""Your logged time as a calendar, for Outlook.

`_Time tracking.ics` (in the first project folder) lists every time entry from the last year.
Subscribe to it from Outlook through a Dropbox share link and your tracked time shows up as a
calendar that updates itself. Or export a batch of only the new entries and double-click it to
add them to your own calendar.

The phone app writes the same file (mobile/timecal.js) with byte-identical output, so the two
apps never fight over it. Event UIDs start with "rt-" so a later calendar import can tell these
apart from real meetings.
"""
import json
import os
from datetime import date, datetime, timedelta, timezone

from .store import write_atomic

FEED = "_Time tracking.ics"
STATE = ".time-exported.json"
UID_PREFIX = "rt-"
WINDOW_DAYS = 366


def _esc(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line):
    """iCalendar lines are at most 75 bytes; continuation lines start with a space."""
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > (75 if not out else 74):
            out.append(cur)
            cur = ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n ".join(out)


def _utc(local_iso):
    """Wall-clock time on this computer ("2026-11-28T13:15:21") -> UTC as calendars expect ("20261128T181521Z").

    Times without a zone are read by some calendars (Outlook) as UTC, which would shift them by hours,
    and Outlook skips events whose DTSTAMP isn't in UTC."""
    t = datetime.fromisoformat(local_iso[:19])
    return t.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _fmt_hours(h):
    return f"{h:.2f}".rstrip("0").rstrip(".")


def _add_minutes(day, hhmm, minutes):
    t = datetime.strptime(f"{day} {hhmm}", "%Y-%m-%d %H:%M") + timedelta(minutes=minutes)
    return t.strftime("%Y-%m-%dT%H:%M:00")


def event_lines(entry, project_title):
    hours = entry.get("hours")
    activity = entry.get("activity") or "Work"
    summary = f"{project_title}: {activity}" + (f" ({_fmt_hours(hours)} h)" if hours else "")
    lines = ["BEGIN:VEVENT", f"UID:{UID_PREFIX}{entry['id']}@research-tracker",
             f"DTSTAMP:{_utc(entry.get('created') or entry['date'] + 'T00:00:00')}"]
    start, end = entry.get("start"), entry.get("end")
    if start:
        start_iso = f"{entry['date']}T{start}:00"
        end_iso = f"{entry['date']}T{end}:00" if end else ""
        if end_iso <= start_iso:  # no end, or it rounds to the start: use the hours, at least a minute
            end_iso = _add_minutes(entry["date"], start, max(1, round((hours or 0) * 60)))
        lines += [f"DTSTART:{_utc(start_iso)}", f"DTEND:{_utc(end_iso)}"]
    else:
        d = date.fromisoformat(entry["date"])
        lines += [f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}"]
    desc = entry.get("text", "") + f"\nLogged in Research Tracker ({entry.get('source') or 'manual'})"
    lines += [f"SUMMARY:{_esc(summary)}", f"DESCRIPTION:{_esc(desc)}", "CATEGORIES:Research Tracker",
              "TRANSP:TRANSPARENT", "END:VEVENT"]
    return lines


def entries(store, today=None):
    """(entry, project title) for every time entry in the window, oldest first."""
    since = ((today or date.today()) - timedelta(days=WINDOW_DAYS)).isoformat()
    out = []
    for proj in store.projects():
        for t in store.items(proj, "timeline"):
            if not t["auto"] and t.get("kind") == "work" and t["date"] >= since:
                out.append((t, proj["title"]))
    return sorted(out, key=lambda x: (x[0]["date"], x[0].get("start") or "", x[0]["id"]))


def calendar(items, name="Research Tracker time"):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Research Tracker//Time entries//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{_esc(name)}",
             # Ask subscribers to re-read hourly (Outlook decides, but honours this as a hint).
             "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"]
    for entry, title in sorted(items, key=lambda x: (x[0]["date"], x[0].get("start") or "", x[0]["id"])):
        lines += event_lines(entry, title)
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def write_feed(store, today=None):
    """Keep the subscription file up to date. Returns its path (or None without project folders)."""
    if not store.roots:
        return None
    if not store.projects():
        return None  # can't see any projects (e.g. folder not readable): never replace the calendar with an empty one
    path = os.path.join(store.roots[0], FEED)
    text = calendar(entries(store, today))
    try:
        with open(path, encoding="utf-8", newline="") as f:
            if f.read() == text:
                return path
    except OSError:
        pass
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return path


def _state_path(store):
    return os.path.join(store.roots[0], STATE)


def exported_ids(store):
    try:
        with open(_state_path(store), encoding="utf-8") as f:
            return set(json.load(f).get("exported", []))
    except (OSError, ValueError):
        return set()


def new_batch(store, today=None):
    """Time entries not yet exported in a batch: (calendar text, entries)."""
    done = exported_ids(store)
    items = [(e, t) for e, t in entries(store, today) if e["id"] not in done]
    return calendar(items, "Research Tracker time (new entries)"), items


def mark_exported(store, items):
    done = exported_ids(store) | {e["id"] for e, _ in items}
    write_atomic(_state_path(store), json.dumps({"exported": sorted(done)}, indent=1))


# --------------------------------------------------------------------------- for a Power Automate flow (New Outlook)

FLOW_FILE = "_Time for Outlook.json"
FLOW_DAYS = 30


def flow_events(store, today=None):
    """The last FLOW_DAYS days of time entries, as a Power Automate flow puts them into an Outlook calendar:
    local times (the flow sets the time zone), all-day events for entries without times."""
    today = today or date.today()
    since = today - timedelta(days=FLOW_DAYS)
    events = []
    for entry, title in entries(store, today):
        if entry["date"] < since.isoformat():
            continue
        hours = entry.get("hours")
        activity = entry.get("activity") or "Work"
        subject = f"{title}: {activity}" + (f" ({_fmt_hours(hours)} h)" if hours else "")
        body = (entry.get("text") or "") + f"\nLogged in Research Tracker ({entry.get('source') or 'manual'})"
        start, end = entry.get("start"), entry.get("end")
        if start:
            s = datetime.fromisoformat(f"{entry['date']}T{start}:00")
            e = datetime.fromisoformat(f"{entry['date']}T{end}:00") if end else s
            if e <= s:
                e = s + timedelta(minutes=max(1, round((hours or 0) * 60)))
            events.append({"subject": subject, "body": body, "all_day": False,
                           "start": s.strftime("%Y-%m-%dT%H:%M:%S"), "end": e.strftime("%Y-%m-%dT%H:%M:%S")})
        else:
            d = date.fromisoformat(entry["date"])
            events.append({"subject": subject, "body": body, "all_day": True,
                           "start": f"{d}T00:00:00", "end": f"{d + timedelta(days=1)}T00:00:00"})
    return {"since": f"{since}T00:00:00", "until": f"{today + timedelta(days=2)}T00:00:00", "events": events}


def write_flow_file(store, today=None):
    """Keep the file a Power Automate flow reads (in the first project folder) current. Returns its path."""
    if not store.roots or not store.projects():
        return None  # can't see the projects: never replace the list with an empty one
    path = os.path.join(store.roots[0], FLOW_FILE)
    text = json.dumps(flow_events(store, today), ensure_ascii=False, indent=1)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return path
    except OSError:
        pass
    write_atomic(path, text)
    return path
