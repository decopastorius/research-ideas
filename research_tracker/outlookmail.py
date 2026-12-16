"""Log emails you file in Outlook as time entries (legacy Outlook for Mac).

Choose a mail folder in Outlook (e.g. "Research Tracker", or a path such as "Inbox/1 Projects").
The Mac app adds a subfolder named after each current project, and reads only the folders it made
itself (remembered by Outlook's folder id): your own folders there are never read, and if one
already has a project's name, the app's folder is called "<project> (log time)" instead. Move or drag an email into a project's subfolder, on any device, and while
Outlook is open on the Mac the app:

* adds a time entry for it (15 minutes from when it was received, or sent for your own emails), for
  you to classify and adjust; emails of one conversation within 15 minutes share one entry;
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

from . import emailclass, mailimport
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

# argv: folder name or path ("Inbox/1 Projects").
# Returns, per subfolder: name US folder id US message id US message id ... RS
LIST_SCRIPT = _FIND + r'''
on run argv
	set RS to character id 30
	set US to character id 31
	set top to my resolvePath(item 1 of argv)
	if top is missing value then return "NOFOLDER"
	tell application "Microsoft Outlook"
		set out to ""
		repeat with f in mail folders of top
			set out to out & (name of f) & US & ((id of f) as text)
			repeat with m in messages of f
				set out to out & US & ((id of m) as text)
			end repeat
			set out to out & RS
		end repeat
	end tell
	return out
end run
'''

# argv: folder name or path, then names of subfolders to create. Returns their ids (RS-separated, "!" if it failed)
# and, last, "ERR:" and the first error.
CREATE_SCRIPT = _FIND + r'''
on run argv
	set RS to character id 30
	set top to my resolvePath(item 1 of argv)
	if top is missing value then return "NOFOLDER"
	set out to ""
	set firstErr to ""
	tell application "Microsoft Outlook"
		repeat with i from 2 to count of argv
			try
				set f to make new mail folder at top with properties {name:(item i of argv)}
				set out to out & ((id of f) as text) & RS
			on error errMsg
				set out to out & "!" & RS
				if firstErr is "" then set firstErr to errMsg
			end try
		end repeat
	end tell
	return out & "ERR:" & firstErr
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


CLASH = " (log time)"  # added when you already have a folder with the project's name


def folder_name(proj):
    """Outlook folder name for a project: its title (Outlook doesn't allow some characters in folder names)."""
    return re.sub(r"[/\\:]+", "-", proj["title"]).strip()[:80] or proj["key"]


def parse_list(out):
    """{folder id: (name, [message ids])}"""
    folders = {}
    for rec in out.split(RS):
        parts = rec.strip("\n").split(US)
        if len(parts) >= 2 and parts[1]:
            folders[parts[1]] = (parts[0], [p for p in parts[2:] if p])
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
    """Time entries for newly logged emails, at the time each email was received (or sent, for yours):
    `minutes` from it. Emails of one conversation within `minutes` of each other share one entry.
    `now` is used only for an email without a date. Returns the number of entries made."""
    made = 0
    for msgs in new_threads.values():
        timed = sorted(((m.get("when") or now).replace(second=0, microsecond=0), i, m) for i, m in enumerate(msgs))
        clusters = []
        for when, _, m in timed:
            last = clusters[-1] if clusters else None
            if last and when.date() == last["start"].date() and when <= last["end"]:
                last["msgs"].append(m)
                last["end"] = max(last["end"], when + timedelta(minutes=minutes))
            else:
                clusters.append({"start": when, "end": when + timedelta(minutes=minutes), "msgs": [m]})
        for c in clusters:
            start = c["start"]
            end = min(c["end"], start.replace(hour=23, minute=59))  # an entry stays within its day
            if end <= start:
                end = start + timedelta(minutes=1) if start.hour * 60 + start.minute < 1439 else start
            hours = round((end - start).total_seconds() / 3600, 2)
            group = c["msgs"]
            subject = mailimport.clean_subject(group[0]["subject"]) or "(no subject)"
            text = f"Email: {subject}" + (f" ({len(group)} emails)" if len(group) > 1 else "") + f"\nWith: {_who(group)}"
            topic, activity = emailclass.classify_group(group)
            if topic:
                text += f"\nTopic: {topic} (suggested from the email; check the activity)"
            store.log(proj, text, kind="work", auto=False, when=start.date().isoformat(), hours=hours,
                      start=start.strftime("%H:%M"), end=end.strftime("%H:%M"), source="email", activity=activity,
                      activity_by="auto", activity_why=f"email about {topic.lower()}" if topic else "email")
            made += 1
    if made:
        from . import overlap
        overlap.reconcile(store, proj)  # never double-count time you recorded yourself
    return made


def scan(store, folder, state_path=STATE, run=None, now=None, minutes=DEFAULT_MINUTES):
    """Log new emails filed in the project subfolders of `folder`. Returns a summary dict."""
    folder = (folder or "").strip().strip("/").strip()  # "Inbox/1 Projects/" works too
    if not folder or not store or not store.roots:
        return None
    run = run or _osascript
    with _lock:
        state = load_state(state_path)
        if state["folder"] != folder:
            state = {"folder": folder, "done": [], "created": {}}
        created = state.setdefault("created", {})  # Outlook folder id -> project key: the only folders ever read
        projects = {p["key"]: p for p in store.projects() if p["writable"]}
        result = {"at": (now or datetime.now()).isoformat(timespec="seconds"), "emails": 0, "entries": 0, "error": ""}
        missing = f'Outlook has no mail folder "{folder}". Check the name or path in Settings (e.g. Inbox/1 Projects).'
        try:
            out = run(LIST_SCRIPT, [folder])
            if out.strip() == "NOFOLDER":
                raise OutlookError(missing)
            listing = parse_list(out)
            for fid in [f for f in created if f not in listing]:
                del created[fid]  # you deleted it: made again below if the project is current
            # A folder for each current project that doesn't have one yet, named after it; never one of yours.
            names = {name for name, _ in listing.values()}
            have = set(created.values())
            to_make = []
            for key, p in sorted(projects.items()):
                if p["status"] in ACTIVE and key not in have:
                    name = folder_name(p)
                    if name in names:
                        name += CLASH
                    if name not in names:
                        to_make.append((key, name))
                        names.add(name)
            if to_make:
                made = run(CREATE_SCRIPT, [folder] + [n for _, n in to_make])
                if made.strip() == "NOFOLDER":
                    raise OutlookError(missing)
                parts = made.split(RS)
                err = parts.pop()[4:] if parts and parts[-1].startswith("ERR:") else ""
                for (key, name), fid in zip(to_make, parts):
                    if fid and fid != "!":
                        created[fid] = key
                if err:
                    result["error"] = f"Outlook couldn't create a project folder: {err}"
            done = set(state["done"])
            wanted = {oid: created[fid] for fid, (_, ids) in listing.items() if fid in created and created[fid] in projects
                      for oid in ids if oid not in done}
            details = parse_details(run(DETAIL_SCRIPT, list(wanted))) if wanted else {}
            per_project = {}
            for oid, msg in details.items():
                per_project.setdefault(wanted[oid], []).append(msg)
            when = now or datetime.now()
            for key, msgs in per_project.items():
                proj = projects[key]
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
