"""Emails from every project folder in Outlook, through one Power Automate flow (New Outlook).

The flow asks Outlook (Microsoft Graph, through its "Send an HTTP request" action) for the folders
under `1 Projects` and, for each, the emails moved in during the last hour (a second, nightly copy:
all emails). It saves each folder's answer as a JSON file in `_Outlook emails/` in your first project
folder: {"folder": "<folder name>", "value": [<emails: subject, from, to, cc, received, message id,
first lines>]}. Nothing per project to set up in Power Automate.

Each Outlook folder belongs to the project whose "Outlook folder" (project page › Edit) has its name,
or else whose title or folder name matches it. Folders matching no project are listed on the
dashboard to link (or to mark as not a project); their emails wait until then. Each email then gets a
time entry at its received time and joins the project's conversations, like the other email routes,
never twice. The files are deleted once read; only date, subject and people are kept.
"""
import json
import os
import re
from datetime import datetime, timezone

from . import mailimport, maildrop

FOLDER = "_Outlook emails"
STATE = os.path.join(os.path.expanduser("~"), ".research-tracker", "outlook-folders.json")
PENDING_MAX = 3000  # emails kept per unlinked folder until it's linked


def _norm(name):
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def load_state(path=None):
    try:
        with open(path or STATE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.setdefault("unlinked", {})  # folder name -> {"seen": iso, "pending": [messages]}
    data.setdefault("ignored", [])
    data.setdefault("retry", {})  # folder name -> messages that couldn't be logged last time
    data.setdefault("folders", {})  # every folder seen: name -> {"seen": iso, "project": key or "", "emails": n}
    return data


def save_state(state, path=None):
    path = path or STATE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def project_for(folder, projects):
    """The project an Outlook folder belongs to, or None."""
    n = _norm(folder)
    for p in projects:
        if _norm(p["meta"].get("outlook_folder", "")) == n:
            return p
    for p in projects:
        if n and n in (_norm(p["title"]), _norm(p["key"]), _norm(os.path.basename(p["path"]))):
            return p
    return None


def _person(x):
    e = (x or {}).get("emailAddress") or {}
    return ((e.get("name") or "").strip(), (e.get("address") or "").strip().lower())


def _when(text):
    """Outlook's times are UTC ("2026-12-16T14:05:00Z", maybe with fractions): local time here."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", text or "")
    if not m:
        return None
    t = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc)
    return t.astimezone().replace(tzinfo=None)


def message(m):
    """An email from Outlook's answer, in mailimport's form (plus the first lines, used and never kept)."""
    people = lambda key: [p for p in (_person(x) for x in m.get(key) or []) if p[0] or p[1]]
    frm = _person(m.get("from") or m.get("sender"))
    rec = mailimport._record(m.get("internetMessageId") or "", _when(m.get("receivedDateTime")), m.get("subject") or "",
                             [frm] if (frm[0] or frm[1]) else [], people("toRecipients"), people("ccRecipients"))
    rec["preview"] = m.get("bodyPreview") or ""
    return rec


def _files(store):
    folder = os.path.join(store.roots[0], FOLDER)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names if n.lower().endswith(".json") and not n.startswith(".")]


def scan(store, state_path=None, now=None):
    """Read the flow's files. Returns {"emails", "entries", "unlinked": [folder names]}."""
    result = {"emails": 0, "entries": 0, "unlinked": []}
    if not store or not store.roots:
        return result
    os.makedirs(os.path.join(store.roots[0], FOLDER), exist_ok=True)
    state = load_state(state_path)
    projects = [p for p in store.projects() if p["writable"]]
    by_folder, done = {}, []
    now_ts = datetime.now().timestamp()
    for path in _files(store):
        try:
            if now_ts - os.path.getmtime(path) < 5:
                continue  # Dropbox may still be writing it
            with open(path, encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        done.append(path)
        name = (data.get("folder") or "").strip()
        if name:
            by_folder.setdefault(name, []).extend(message(m) for m in data.get("value") or [] if isinstance(m, dict))
    # Emails that couldn't be logged last time
    for name, pending in state.pop("retry", {}).items():
        for m in pending:
            m["when"] = _when(m["when"]) if isinstance(m.get("when"), str) and "T" in m["when"] and m["when"].endswith("Z") \
                else (datetime.fromisoformat(m["when"]) if isinstance(m.get("when"), str) and m["when"] else None)
        by_folder.setdefault(name, []).extend(pending)
    state["retry"] = {}
    # Emails of folders linked since they arrived
    for name in list(state["unlinked"]):
        if project_for(name, projects) or name in state["ignored"]:
            pending = state["unlinked"].pop(name).get("pending", [])
            if name not in state["ignored"]:
                for m in pending:
                    w = m.get("when")
                    m["when"] = datetime.fromisoformat(w) if isinstance(w, str) and w else (w or None)
                by_folder.setdefault(name, []).extend(pending)
    when = now or datetime.now()
    for name, msgs in by_folder.items():
        proj = project_for(name, projects) if name not in state["ignored"] else None
        seen = state["folders"].setdefault(name, {"emails": 0})
        seen.update(seen=when.isoformat(timespec="seconds"), project=proj["key"] if proj else "")
        seen["emails"] = max(seen.get("emails", 0), len(msgs))
        if name in state["ignored"]:
            continue
        if proj is None:
            entry = state["unlinked"].setdefault(name, {"pending": []})
            entry["seen"] = when.isoformat(timespec="seconds")
            known = {m["id"] for m in entry["pending"]}
            entry["pending"] += [{**m, "when": m["when"].isoformat() if m["when"] else "", "preview": ""}
                                 for m in msgs if m["id"] not in known]
            entry["pending"] = entry["pending"][-PENDING_MAX:]
            continue
        try:
            new = mailimport.record_messages(store, proj, msgs)
            result["emails"] += sum(len(v) for v in new.values())
            result["entries"] += maildrop.log_untimed(store, proj, msgs, when)
        except Exception:  # one folder's problem mustn't hold up the others: logged, and retried next time
            import traceback
            print(f"Outlook folder {name!r} ({proj['title']}): couldn't log its emails:", flush=True)
            traceback.print_exc()
            result.setdefault("errors", []).append(name)
            state["retry"][name] = [{**m, "when": m["when"].isoformat() if m["when"] else "", "preview": ""} for m in msgs]
    save_state(state, state_path)
    for path in done:
        try:
            os.remove(path)
        except OSError:
            pass
    result["unlinked"] = sorted(state["unlinked"])
    return result


def unlinked(state_path=None, projects=None):
    """[(folder name, emails waiting, best-guess project or None)] for Outlook folders not linked to a project."""
    s = load_state(state_path)
    return [(n, len(v.get("pending", [])), best_guess(n, projects or [])) for n, v in sorted(s["unlinked"].items())]


def ignore(name, state_path=None):
    s = load_state(state_path)
    if name not in s["ignored"]:
        s["ignored"].append(name)
    s["unlinked"].pop(name, None)
    save_state(s, state_path)


STOP = {"and", "the", "of", "for", "in", "on", "a", "an", "to", "with", "de", "da", "do", "e", "study", "project"}


def _words(text):
    words = {w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(w) > 1 and w not in STOP}
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in words}  # platelets = platelet


def best_guess(folder, projects):
    """The project whose name shares the most words with the folder's (at least one), or None."""
    fw = _words(folder)
    scored = []
    for p in projects:
        overlap = len(fw & (_words(p["title"]) | _words(os.path.basename(p["path"])) | _words(p["key"])))
        if overlap:
            scored.append((overlap, p["title"].lower(), p))
    scored.sort(key=lambda x: (-x[0], x[1]))
    if not scored or (len(scored) > 1 and scored[0][0] == scored[1][0]):
        return None  # nothing in common, or a tie: let you choose
    return scored[0][2]


def overview(store, state_path=None):
    """[{name, project, how, seen, waiting, guess}] for every folder known: seen by the flow, waiting to be
    linked, marked as not a project, or named in a project's Outlook folder."""
    s = load_state(state_path)
    projects = [p for p in store.projects() if p["writable"]]
    names = set(s["folders"]) | set(s["unlinked"]) | set(s["ignored"])
    names |= {p["meta"].get("outlook_folder") for p in projects if p["meta"].get("outlook_folder")}
    out = []
    for name in sorted(names, key=str.lower):
        info = s["folders"].get(name) or s["unlinked"].get(name) or {}
        waiting = len(s["unlinked"].get(name, {}).get("pending", []))
        row = {"name": name, "project": None, "how": "", "seen": info.get("seen", ""), "waiting": waiting, "guess": None}
        if name in s["ignored"]:
            row["how"] = "not a project"
        else:
            proj = project_for(name, projects)
            if proj:
                row["project"] = proj
                row["how"] = "chosen" if _norm(proj["meta"].get("outlook_folder", "")) == _norm(name) else "name"
            else:
                row["guess"] = best_guess(name, projects)
        out.append(row)
    return out


def unignore(name, state_path=None):
    s = load_state(state_path)
    if name in s["ignored"]:
        s["ignored"].remove(name)
    save_state(s, state_path)
