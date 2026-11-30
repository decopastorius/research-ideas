"""Put your time entries straight into a calendar in Outlook for Mac (legacy Outlook).

Organizations often block Outlook from subscribing to outside calendars, so instead the Mac app
writes each time entry as an event in a calendar you choose (one in your work account, so it syncs
to Outlook on the web and your phone). It uses Outlook's AppleScript support, which only legacy
Outlook for Mac has.

Which event belongs to which time entry is remembered on this Mac in
~/.research-tracker/outlook-sync.json, so corrected entries update their event and deleted
entries remove it. Events are never touched in any other calendar.

The planning (`plan`) is plain Python and tested anywhere; only `run_script` needs a Mac.
"""
import hashlib
import html
import json
import os
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta

from . import timecal

STATE = os.path.join(os.path.expanduser("~"), ".research-tracker", "outlook-sync.json")

# argv: calendar name, then per operation: "delete" oid  |  "create"/"update" oid subject
#   y mo d h mi (start)  y mo d h mi (end)  allday body   -> 15 items in all
SCRIPT = r'''
on mkdate(y, mo, d, h, mi)
	set t to current date
	set day of t to 1
	set year of t to (y as integer)
	set month of t to (mo as integer)
	set day of t to (d as integer)
	set hours of t to (h as integer)
	set minutes of t to (mi as integer)
	set seconds of t to 0
	return t
end mkdate

on run argv
	set calName to item 1 of argv
	set out to {}
	set firstErr to ""
	tell application "Microsoft Outlook"
		set cals to every calendar whose name is calName
		if (count of cals) is 0 then return "NOCAL"
		set cal to item 1 of cals
		set i to 2
		repeat while i <= (count of argv)
			set op to item i of argv
			set oid to item (i + 1) of argv
			if op is "delete" then
				try
					delete calendar event id (oid as integer)
				end try
				set end of out to "-"
				set i to i + 2
			else
				try
				set subj to item (i + 2) of argv
				set s to my mkdate(item (i + 3) of argv, item (i + 4) of argv, item (i + 5) of argv, item (i + 6) of argv, item (i + 7) of argv)
				set e to my mkdate(item (i + 8) of argv, item (i + 9) of argv, item (i + 10) of argv, item (i + 11) of argv, item (i + 12) of argv)
				set allDay to ((item (i + 13) of argv) is "1")
				set bodyText to item (i + 14) of argv
				set isDone to false
				if op is "update" then
					try
						set ev to calendar event id (oid as integer)
						set subject of ev to subj
						set all day flag of ev to allDay
						set start time of ev to s
						set end time of ev to e
						set content of ev to bodyText
						set end of out to ((id of ev) as text)
						set isDone to true
					on error
						try -- half-updated or gone: replace it with a fresh event below
							delete calendar event id (oid as integer)
						end try
					end try
				end if
				if not isDone then
					try
						set ev to make new calendar event at cal with properties {subject:subj, start time:s, end time:e, all day flag:allDay, content:bodyText, free busy status:free}
					on error
						set ev to make new calendar event with properties {calendar:cal, subject:subj, start time:s, end time:e, all day flag:allDay, content:bodyText, free busy status:free}
					end try
					set end of out to ((id of ev) as text)
				end if
				on error errMsg
					set end of out to "!"
					if firstErr is "" then set firstErr to errMsg
				end try
				set i to i + 15
			end if
		end repeat
	end tell
	set end of out to "ERR:" & firstErr
	set AppleScript's text item delimiters to linefeed
	return out as text
end run
'''

_lock = threading.Lock()


def event_fields(entry, project_title):
    """(subject, start datetime, end datetime, all day?, HTML body) for a time entry, in local time."""
    hours = entry.get("hours")
    activity = entry.get("activity") or "Work"
    subject = f"{project_title}: {activity}" + (f" ({timecal._fmt_hours(hours)} h)" if hours else "")
    start, end = entry.get("start"), entry.get("end")
    if start:
        s = datetime.fromisoformat(f"{entry['date']}T{start}:00")
        e = datetime.fromisoformat(f"{entry['date']}T{end}:00") if end else s
        if e <= s:  # no end, or it rounds to the start: use the hours, at least a minute
            e = s + timedelta(minutes=max(1, round((hours or 0) * 60)))
        all_day = False
    else:
        s = datetime.fromisoformat(f"{entry['date']}T00:00:00")
        e, all_day = s + timedelta(days=1), True
    text = (entry.get("text") or "") + f"\nLogged in Research Tracker ({entry.get('source') or 'manual'})"
    body = html.escape(text).replace("\n", "<br>")
    return subject, s, e, all_day, body


def _args(fields):
    subject, s, e, all_day, body = fields
    parts = lambda t: [str(t.year), str(t.month), str(t.day), str(t.hour), str(t.minute)]
    return [subject] + parts(s) + parts(e) + ["1" if all_day else "0", body]


def _sig(calendar, fields):
    subject, s, e, all_day, body = fields
    raw = json.dumps([calendar, subject, s.isoformat(), e.isoformat(), all_day, body])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def load_state(path=STATE):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.setdefault("calendar", "")
    data.setdefault("events", {})
    return data


def save_state(state, path=STATE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def plan(items, state, calendar, since, deletes_safe=True):
    """Operations to bring the calendar in line with the time entries.

    items: [(entry, project title)] in the window. Returns [(op, entry id, oid, fields-or-None)].
    Entries older than `since` have left the window, not been deleted, so their events stay.
    """
    known = state["events"] if state.get("calendar") == calendar else {}
    ops, seen = [], set()
    for entry, title in items:
        fields = event_fields(entry, title)
        rec = known.get(entry["id"])
        seen.add(entry["id"])
        if not rec:
            ops.append(("create", entry["id"], "", fields))
        elif rec.get("sig") != _sig(calendar, fields):
            ops.append(("update", entry["id"], rec["oid"], fields))
    if deletes_safe:
        for eid, rec in known.items():
            if eid not in seen and rec.get("date", "") >= since:
                ops.append(("delete", eid, rec["oid"], None))
    return ops


def run_script(calendar, ops):
    """Run the operations in Outlook. Returns (event ids, one per operation: "!" where it failed; first error)."""
    argv = [calendar]
    for op, _, oid, fields in ops:
        argv += [op, str(oid or "0")] + (_args(fields) if fields else [])
    r = subprocess.run(["osascript", "-e", SCRIPT] + argv, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise OutlookError(explain(r.stderr))
    out = r.stdout.strip()
    if out == "NOCAL":
        raise OutlookError(f'Outlook has no calendar called "{calendar}". Create it in Outlook (see Settings), '
                           "or correct the name in Settings.")
    lines = out.split("\n")
    err = lines.pop()[4:] if lines and lines[-1].startswith("ERR:") else ""
    return lines, err


class OutlookError(Exception):
    pass


def explain(stderr):
    if "-1743" in stderr or "Not authorized" in stderr:
        return ("macOS hasn't allowed Research Tracker to control Outlook. Open System Settings › Privacy & Security › "
                "Automation, and under Terminal (or Python) turn on Microsoft Outlook.")
    if "-600" in stderr:
        return "Outlook isn't running."
    return "Outlook reported an error: " + (stderr.strip().splitlines() or ["unknown"])[-1]


def outlook_running():
    r = subprocess.run(["osascript", "-e", 'application "Microsoft Outlook" is running'],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip() == "true"


def sync(store, calendar, state_path=STATE, runner=None, today=None):
    """Bring the Outlook calendar in line with your time entries. Returns a summary dict
    (also saved as the state's "last") with counts, or an "error"."""
    calendar = (calendar or "").strip()
    if not calendar or not store or not store.roots:
        return None
    with _lock:
        state = load_state(state_path)
        if state.get("calendar") != calendar:
            state = {"calendar": calendar, "events": {}}  # a new calendar starts afresh
        since = ((today or date.today()) - timedelta(days=timecal.WINDOW_DAYS)).isoformat()
        projects = store.projects()
        items = timecal.entries(store, today)
        # Never delete events because the folders couldn't be read.
        ops = plan(items, state, calendar, since, deletes_safe=bool(projects) and not store.blocked_roots())
        result = {"at": datetime.now().isoformat(timespec="seconds"), "created": 0, "updated": 0, "deleted": 0,
                  "error": ""}
        if ops:
            try:
                ids, err = (runner or run_script)(calendar, ops)
            except (OutlookError, OSError, subprocess.SubprocessError) as e:
                result["error"] = str(e)
                ids = None
            if ids is not None:
                dates = {e["id"]: e["date"] for e, _ in items}
                failed = 0
                for (op, eid, _, fields), oid in zip(ops, ids):
                    if oid == "!":
                        failed += 1
                    elif op == "delete":
                        state["events"].pop(eid, None)
                        result["deleted"] += 1
                    else:
                        state["events"][eid] = {"oid": oid, "sig": _sig(calendar, fields), "date": dates[eid]}
                        result["created" if op == "create" else "updated"] += 1
                if failed:
                    result["error"] = f"{failed} entr{'y' if failed == 1 else 'ies'} couldn't be written to Outlook: {err}"
        state["last"] = result
        save_state(state, state_path)
        return result


def last_result(path=STATE):
    return load_state(path).get("last")


def available():
    return sys.platform == "darwin"


def sync_if_ready(store, calendar, state_path=STATE):
    """Sync when it can work: on a Mac, with a calendar chosen and Outlook open (it's never started for this)."""
    if not available() or not (calendar or "").strip():
        return None
    try:
        if not outlook_running():
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    return sync(store, calendar, state_path)


def sync_soon(store, calendar):
    """Sync in the background (after a time entry changes), without holding up the page."""
    if available() and (calendar or "").strip():
        threading.Thread(target=sync_if_ready, args=(store, calendar), name="outlook-sync", daemon=True).start()
