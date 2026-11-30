"""Log emails you file in Outlook as time entries (legacy Outlook for Mac).

Choose a mail folder in Outlook (e.g. "Research Tracker", or a path such as "Inbox/1 Projects").
The Mac app adds a subfolder "Log time - <project>" in it for each current project, and reads only
those: your own folders there, even one named like a project, are never read. Move or drag an email into a project's subfolder, on any device, and while
Outlook is open on the Mac the app:

* adds a time entry for it (15 minutes by default, ending when it was picked up), for you to
  classify and adjust; emails of one conversation filed together make one entry;
* records the email in the project's conversations (Discussions), like an exported folder.

Only the date and time, subject, sender and recipients are read, never the message body. The
emails stay where you put them; each is logged once (remembered by its Outlook id on this Mac and
by its Message-ID in the project, so an email also imported from an export isn't counted twice).
"""
import json
import os
import re
import subprocess
import threading
from datetime import datetime, timedelta

from . import mailimport
from .outlook import OutlookError, explain

STATE = os.path.join(os.path.expanduser("~"), ".research-tracker", "outlook-mail.json")
DEFAULT_MINUTES = 15
ACTIVE = ("seed", "exploring", "active", "writing", "submitted")  # stages that get a folder
RS, US = "\x1e", "\x1f"

_FIND = r'''
on findFolder(theFolders, wanted, depth)
	tell application "Microsoft Outlook"
		repeat with f in theFolders
			if name of f is wanted then return f
		end repeat
		if depth > 0 then
			repeat with f in theFolders
				set r to my findFolder(mail folders of f, wanted, depth - 1)
				if r is not missing value then return r
			end repeat
		end if
	end tell
	return missing value
end findFolder

on topFolder(wanted)
	tell application "Microsoft Outlook"
		try
			repeat with acc in exchange accounts
				set r to my findFolder(mail folders of acc, wanted, 2)
				if r is not missing value then return r
			end repeat
		end try
		return my findFolder(mail folders, wanted, 3)
	end tell
end topFolder

-- "Inbox/1 Projects": find the first part anywhere, then go down by name.
on resolvePath(thePath)
	set AppleScript's text item delimiters to "/"
	set parts to text items of thePath
	set AppleScript's text item delimiters to ""
	set cur to my topFolder(item 1 of parts)
	if cur is missing value then return missing value
	tell application "Microsoft Outlook"
		repeat with i from 2 to count of parts
			set found to missing value
			repeat with f in mail folders of cur
				if name of f is (item i of parts) then
					set found to f
					exit repeat
				end if
			end repeat
			if found is missing value then return missing value
			set cur to found
		end repeat
	end tell
	return cur
end resolvePath
'''

# argv: folder name or path ("Inbox/1 Projects"), then project folder names to create if missing.
# Returns, per subfolder: name US id US id ... RS
LIST_SCRIPT = _FIND + r'''
on run argv
	set RS to character id 30
	set US to character id 31
	set top to my resolvePath(item 1 of argv)
	if top is missing value then return "NOFOLDER"
	tell application "Microsoft Outlook"
		set existing to name of every mail folder of top
		repeat with i from 2 to count of argv
			if existing does not contain (item i of argv) then
				try
					make new mail folder at top with properties {name:(item i of argv)}
				end try
			end if
		end repeat
		set out to ""
		repeat with f in mail folders of top
			set out to out & (name of f)
			repeat with m in messages of f
				set out to out & US & ((id of m) as text)
			end repeat
			set out to out & RS
		end repeat
	end tell
	return out
end run
'''

# argv: message ids. Returns per message: id US sent US received US sender US to US cc US subject US message-id RS
# (people as "name <address>" joined by character 29).
DETAIL_SCRIPT = r'''
on stamp(d)
	if d is missing value then return ""
	return ((year of d) as text) & "-" & ((month of d as integer) as text) & "-" & ((day of d) as text) & " " & ((hours of d) as text) & ":" & ((minutes of d) as text) & ":" & ((seconds of d) as text)
end stamp

on person(r)
	set n to ""
	set a to ""
	try
		set n to name of r
	end try
	try
		set a to address of r
	end try
	return n & " <" & a & ">"
end person

on run argv
	set RS to character id 30
	set US to character id 31
	set GS to character id 29
	set out to ""
	tell application "Microsoft Outlook"
		repeat with i from 1 to count of argv
			try
				set m to message id ((item i of argv) as integer)
				set toList to ""
				repeat with r in to recipients of m
					set toList to toList & my person(email address of r) & GS
				end repeat
				set ccList to ""
				repeat with r in cc recipients of m
					set ccList to ccList & my person(email address of r) & GS
				end repeat
				set mid to ""
				try
					set h to headers of m
					set AppleScript's text item delimiters to {"Message-ID:", "Message-Id:", "Message-id:"}
					if (count of text items of h) > 1 then
						set rest to text item 2 of h
						set AppleScript's text item delimiters to {return, linefeed}
						set mid to text item 1 of rest
					end if
					set AppleScript's text item delimiters to ""
				end try
				set out to out & (item i of argv) & US & my stamp(time sent of m) & US & my stamp(time received of m) & US & my person(sender of m) & US & toList & US & ccList & US & (subject of m) & US & mid & RS
			end try
		end repeat
	end tell
	return out
end run
'''

_lock = threading.Lock()


def _osascript(script, argv):
    r = subprocess.run(["osascript", "-e", script] + [str(a) for a in argv], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise OutlookError(explain(r.stderr))
    return r.stdout.rstrip("\n")


PREFIX = "Log time - "  # only subfolders named like this (made by the app) are ever read


def folder_name(proj):
    """Outlook folder name for a project. The prefix keeps it apart from your own folders, even one
    with the project's name (Outlook doesn't allow some characters in folder names)."""
    return PREFIX + (re.sub(r"[/\\:]+", "-", proj["title"]).strip()[:80] or proj["key"])


def parse_list(out):
    """{subfolder name: [outlook ids]}"""
    folders = {}
    for rec in out.split(RS):
        if rec.strip("\n"):
            parts = rec.strip("\n").split(US)
            folders[parts[0]] = [p for p in parts[1:] if p]
    return folders


def _when(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _people(text):
    out = []
    for item in text.split("\x1d"):
        m = re.match(r"^(.*?)\s*<([^>]*)>$", item.strip())
        if m and (m.group(1) or m.group(2)):
            out.append((m.group(1).strip(), m.group(2).strip().lower()))
    return out


def parse_details(out):
    """{outlook id: message record in mailimport's form}"""
    found = {}
    for rec in out.split(RS):
        parts = rec.strip("\n").split(US)
        if len(parts) < 8:
            continue
        oid, sent, received, sender, to, cc, subject, mid = parts[:8]
        when = _when(sent) or _when(received)
        found[oid] = mailimport._record(mid.strip(), when, subject, _people(sender), _people(to), _people(cc))
    return found


def load_state(path=STATE):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.setdefault("folder", "")
    data.setdefault("done", [])
    return data


def save_state(state, path=STATE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def _who(msgs):
    names = []
    for m in msgs:
        for n, a in m["from"] + m["to"] + m["cc"]:
            label = n or a
            if label and label not in names:
                names.append(label)
    return ", ".join(names[:4]) + (" …" if len(names) > 4 else "")


def log_entries(store, proj, new_threads, now, minutes=DEFAULT_MINUTES):
    """One time entry per conversation filed, ending now. Returns the number made."""
    end = now.replace(second=0, microsecond=0)
    start = max(end - timedelta(minutes=minutes), end.replace(hour=0, minute=0))
    hours = round((end - start).total_seconds() / 3600, 2)
    for msgs in new_threads.values():
        subject = mailimport.clean_subject(msgs[0]["subject"]) or "(no subject)"
        text = f"Email: {subject}" + (f" ({len(msgs)} emails)" if len(msgs) > 1 else "") + f"\nWith: {_who(msgs)}"
        store.log(proj, text, kind="work", auto=False, when=end.date().isoformat(), hours=hours,
                  start=start.strftime("%H:%M"), end=end.strftime("%H:%M"), source="email")
    return len(new_threads)


def scan(store, folder, state_path=STATE, run=None, now=None, minutes=DEFAULT_MINUTES):
    """Log new emails filed in the project subfolders of `folder`. Returns a summary dict."""
    folder = (folder or "").strip()
    if not folder or not store or not store.roots:
        return None
    run = run or _osascript
    with _lock:
        state = load_state(state_path)
        if state["folder"] != folder:
            state = {"folder": folder, "done": []}
        projects = {}
        for p in store.projects():
            if p["writable"]:
                projects.setdefault(folder_name(p), p)
        create = sorted(n for n, p in projects.items() if p["status"] in ACTIVE)
        result = {"at": (now or datetime.now()).isoformat(timespec="seconds"), "emails": 0, "entries": 0, "error": ""}
        try:
            out = run(LIST_SCRIPT, [folder] + create)
            if out.strip() == "NOFOLDER":
                raise OutlookError(f'Outlook has no mail folder called "{folder}". Create it in Outlook (see Settings), '
                                   "or correct the name in Settings.")
            listing = parse_list(out)
            done = set(state["done"])
            # Only the app's own subfolders ("Log time - <project>"); your other folders are never read.
            wanted = {oid: name for name, ids in listing.items() if name.startswith(PREFIX) and name in projects
                      for oid in ids if oid not in done}
            details = parse_details(run(DETAIL_SCRIPT, list(wanted))) if wanted else {}
            per_project = {}
            for oid, msg in details.items():
                per_project.setdefault(wanted[oid], []).append(msg)
            when = now or datetime.now()
            for name, msgs in per_project.items():
                proj = projects[name]
                new = mailimport.record_messages(store, proj, msgs)
                result["emails"] += sum(len(v) for v in new.values())
                result["entries"] += log_entries(store, proj, new, when, minutes)
            state["done"] = sorted(done | set(details))[-20000:]
        except (OutlookError, OSError, subprocess.SubprocessError) as e:
            result["error"] = str(e)
        state["last"] = result
        save_state(state, state_path)
        return result


def last_result(path=STATE):
    return load_state(path).get("last")


def scan_if_ready(store, folder, state_path=STATE):
    """Scan when it can work: on a Mac, with a folder chosen and Outlook open (it's never started for this)."""
    from . import outlook
    if not outlook.available() or not (folder or "").strip():
        return None
    try:
        if not outlook.outlook_running():
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    return scan(store, folder, state_path)
