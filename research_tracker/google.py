"""Gmail and Google Calendar, through a small script in your own Google account (google/ResearchTracker.gs).

* Emails: forward an email to you+<project folder name>@gmail.com (from Outlook on any device). The
  app picks it up within a few minutes as a 15-minute time entry starting when the original email was
  received (emails of one conversation within 15 minutes share one entry) and adds it to the project's conversations. Only the date,
  subject and people are passed on, never the message text.
* Calendar: your time entries from the last 60 days are kept in a Google calendar ("SR&ED time").
  Add your Gmail account to Outlook and the calendar shows up there.

The script is a web app only you can use: every request carries a key that only your Settings and
the script know. Its address and key stay in this computer's settings (outside Dropbox).
"""
import hashlib
import json
import os
import re
import secrets
import threading
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import mailimport, outlookmail, timecal

STATE = os.path.join(os.path.expanduser("~"), ".research-tracker", "google.json")
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "google", "ResearchTracker.gs")
CALENDAR = "SR&ED time"
CALENDAR_DAYS = 60
ACTIVE = outlookmail.ACTIVE

_lock = threading.Lock()


class GoogleError(Exception):
    pass


def new_key():
    return secrets.token_urlsafe(24)


def script_text(key):
    with open(SCRIPT, encoding="utf-8") as f:
        return f.read().replace('const KEY = "PASTE-KEY-HERE";', f'const KEY = "{key}";')


def _call(url, key, action, params=None, body=None, timeout=120):
    """GET (or POST with a JSON body) to the script's web app; returns its JSON answer."""
    query = urllib.parse.urlencode({"key": key, "action": action, **(params or {})})
    full = url + ("&" if "?" in url else "?") + query
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(full, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # follows Google's redirect to the answer
            raw = r.read().decode("utf-8", "replace")
    except OSError as e:
        raise GoogleError(f"Couldn't reach your Google script: {e}")
    try:
        answer = json.loads(raw)
    except ValueError:
        raise GoogleError("Your Google script didn't answer as expected. Check the web app URL in Settings, and that "
                          'the deployment is set to "Who has access: Anyone".')
    if answer.get("error"):
        hint = " (the key in the script doesn't match Settings: copy the script again)" if answer["error"] == "wrong key" else ""
        raise GoogleError(f"Google script: {answer['error']}{hint}")
    return answer


def load_state(path=None):
    path = path or STATE
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.setdefault("done", [])
    return data


def save_state(state, path=None):
    path = path or STATE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def address_for(state, proj):
    """The Gmail address to forward a project's emails to (once the script has told us your address)."""
    addr = state.get("address", "")
    if "@" not in addr:
        return ""
    user, domain = addr.split("@", 1)
    return f"{user}+{proj['key']}@{domain}"


# --------------------------------------------------------------------------- mail

_DATE_FORMATS = ("%A, %B %d, %Y %I:%M %p", "%A, %B %d, %Y at %I:%M %p", "%a, %d %b %Y %H:%M:%S", "%d %B %Y %H:%M",
                 "%B %d, %Y %I:%M %p", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M", "%m/%d/%Y %I:%M %p")


def _original_date(text):
    text = re.sub(r"\s+", " ", (text or "").replace(" ", " ")).strip()
    text = re.sub(r"\s*\(?[+-]\d{4}\)?$|\s+[A-Z]{2,5}$", "", text)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        from email.utils import parsedate_to_datetime
        return mailimport._local(parsedate_to_datetime(text))
    except (TypeError, ValueError, IndexError):
        return None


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


def _forwarded_at(iso):
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def fetch_mail(store, url, key, state, call=_call):
    """Log newly forwarded emails. Returns (emails, entries)."""
    projects = {p["key"]: p for p in store.projects() if p["writable"]}
    current = sorted(k for k, p in projects.items() if p["status"] in ACTIVE)
    answer = call(url, key, "mail", {"projects": ",".join(current)})
    if answer.get("address"):
        state["address"] = answer["address"]
    done = set(state["done"])
    batches = {}  # project -> new messages
    for m in answer.get("messages", []):
        if m["id"] in done or m["project"] not in projects:
            continue
        done.add(m["id"])
        when = _forwarded_at(m["forwarded_at"])
        rec = mailimport._record("", _original_date(m.get("date")) or when, m.get("subject", ""),
                                 _people(m.get("from")), _people(m.get("to")), _people(m.get("cc")))
        rec["id"] = m.get("message_id") or f"<gmail-{m['id']}>"
        batches.setdefault(m["project"], []).append(rec)  # dated when received (forward time if no date)
    emails = entries = 0
    for pkey, msgs in sorted(batches.items()):
        proj = projects[pkey]
        new = mailimport.record_messages(store, proj, msgs)
        emails += sum(len(v) for v in new.values())
        entries += outlookmail.log_entries(store, proj, new, datetime.now())
    state["done"] = sorted(done)[-20000:]
    return emails, entries


# --------------------------------------------------------------------------- calendar

def _utc_iso(local_iso):
    return datetime.fromisoformat(local_iso).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def calendar_events(store, today=None):
    today = today or date.today()
    since = (today - timedelta(days=CALENDAR_DAYS)).isoformat()
    events = []
    for entry, title in timecal.entries(store, today):
        if entry["date"] < since:
            continue
        hours = entry.get("hours")
        activity = entry.get("activity") or "Work"
        ev = {"id": entry["id"], "title": f"{title}: {activity}" + (f" ({timecal._fmt_hours(hours)} h)" if hours else ""),
              "description": (entry.get("text") or "") + f"\nLogged in Research Tracker ({entry.get('source') or 'manual'})"}
        start, end = entry.get("start"), entry.get("end")
        if start:
            s = datetime.fromisoformat(f"{entry['date']}T{start}:00")
            e = datetime.fromisoformat(f"{entry['date']}T{end}:00") if end else s
            if e <= s:
                e = s + timedelta(minutes=max(1, round((hours or 0) * 60)))
            ev.update(start=_utc_iso(s.isoformat()), end=_utc_iso(e.isoformat()), all_day=False)
        else:
            ev.update(start=entry["date"], end=entry["date"], all_day=True)
        events.append(ev)
    return {"name": CALENDAR, "since": since, "until": today.isoformat(), "events": events}


def push_calendar(store, url, key, state, call=_call, today=None):
    """Send the time entries to the Google calendar when they've changed. Returns the script's answer or None."""
    body = calendar_events(store, today)
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    if state.get("calendar_hash") == digest:
        return None
    answer = call(url, key, "calendar", body=body)
    state["calendar_hash"] = digest
    return answer


# --------------------------------------------------------------------------- both

def sync(store, url, key, state_path=None, call=_call):
    """Fetch forwarded emails, then update the calendar. Returns a summary (also kept as state["last"])."""
    url, key = (url or "").strip(), (key or "").strip()
    if not url or not key or not store or not store.roots or not store.projects():
        return None
    with _lock:
        state = load_state(state_path)
        result = {"at": datetime.now().isoformat(timespec="seconds"), "emails": 0, "entries": 0, "calendar": "",
                  "error": ""}
        try:
            result["emails"], result["entries"] = fetch_mail(store, url, key, state, call)
            cal = push_calendar(store, url, key, state, call)
            if cal:
                result["calendar"] = f"{cal.get('created', 0)} added, {cal.get('deleted', 0)} removed"
        except GoogleError as e:
            result["error"] = str(e)
        state["last"] = result
        save_state(state, state_path)
        return result


def last_result(path=None):
    return load_state(path).get("last")


def sync_soon(store, url, key):
    if (url or "").strip() and (key or "").strip():
        threading.Thread(target=sync, args=(store, url, key), name="google-sync", daemon=True).start()
