"""Import email correspondence exported from Outlook into a project.

Put exports in the project's `Correspondence` folder in Dropbox. Outlook for Mac: drag the
project's mail folder to Finder (it becomes an .mbox file) and move it there. Single emails
(.eml from Mac / new Outlook / web, .msg from classic Windows Outlook) work too.

Only the date and time, subject, sender and recipients of each email are recorded, never the
message body. Emails are grouped into one Discussion per conversation (replies and forwards
join their thread), so repeated exports of the same folder never create duplicates: each email
is recognised by its Message-ID. After a file has been read, it is deleted (unless that setting
is turned off), so the email content doesn't stay in Dropbox.
"""
import email
import hashlib
import json
import mailbox
import os
import re
import shutil
from datetime import datetime
from email import policy
from email.header import decode_header, make_header
from email.utils import getaddresses, parsedate_to_datetime

from .store import write_atomic

FOLDER = "Correspondence"
SETTLE_SECONDS = 120  # skip exports still being written (by Outlook or Dropbox)
REGISTRY = ".imported.json"
EXTS = (".mbox", ".eml", ".msg")
# Reply/forward prefixes, including Portuguese and French ones (RES:, ENC:, TR:).
PREFIX_RE = re.compile(r"^\s*((re|fw|fwd|res|enc|tr|aw|wg|rv|sv)\s*(\[\d+\])?\s*:\s*)+", re.I)


def _text(value):
    if value is None:
        return ""
    try:
        return str(make_header(decode_header(str(value)))).strip()
    except Exception:
        return str(value).strip()


def clean_subject(subject):
    return PREFIX_RE.sub("", _text(subject)).strip() or "(no subject)"


def thread_key(subject):
    return re.sub(r"\s+", " ", clean_subject(subject)).lower()


def _people(*values):
    out = []
    for name, addr in getaddresses([_text(v) for v in values if v]):
        if addr or name:
            out.append((name.strip().strip('"'), addr.strip().lower()))
    return out


def _who(people):
    return ", ".join(n or a for n, a in people)


def _local(dt):
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone()  # to this computer's time zone
    return dt.replace(tzinfo=None)


def _record(message_id, when, subject, sender, to, cc):
    if not message_id:
        basis = f"{when}|{_who(sender)}|{subject}"
        message_id = "<no-id-" + hashlib.sha1(basis.encode()).hexdigest()[:16] + ">"
    return {"id": message_id.strip(), "when": when, "subject": _text(subject), "from": sender, "to": to, "cc": cc}


def _from_email(msg):
    try:
        when = _local(parsedate_to_datetime(msg["Date"])) if msg["Date"] else None
    except (TypeError, ValueError):
        when = None
    return _record(_text(msg["Message-ID"]), when, msg["Subject"], _people(msg["From"]),
                   _people(*msg.get_all("To", [])), _people(*msg.get_all("Cc", [])))


def _from_msg_file(path):
    import extract_msg
    m = extract_msg.openMsg(path)
    try:
        when = m.date if isinstance(m.date, datetime) else None
        return [_record(_text(m.messageId), _local(when), m.subject, _people(m.sender),
                        _people(m.to or ""), _people(m.cc or ""))]
    finally:
        m.close()


def read_messages(path):
    """Headers of every email in an export (.mbox file or folder, .eml, .msg)."""
    lower = path.lower()
    if os.path.isdir(path):  # Apple Mail-style "Name.mbox" folder with an "mbox" file inside
        inner = os.path.join(path, "mbox")
        if not os.path.isfile(inner):
            return []
        path, lower = inner, inner.lower() + ".mbox"
    if lower.endswith(".msg"):
        return _from_msg_file(path)
    if lower.endswith(".eml"):
        with open(path, "rb") as f:
            return [_from_email(email.message_from_binary_file(f, policy=policy.default))]
    box = mailbox.mbox(path, factory=lambda f: email.message_from_binary_file(f, policy=policy.default), create=False)
    try:
        return [_from_email(m) for m in box]
    finally:
        box.close()


def _exports(folder):
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if not n.startswith(".") and n.lower().endswith(EXTS)]


def pending_exports(proj):
    return _exports(os.path.join(proj["path"], FOLDER))


def _line(m):
    parts = [m["when"].strftime("%Y-%m-%d %H:%M") if m["when"] else "(no date)", f"From: {_who(m['from'])}"]
    if m["to"]:
        parts.append(f"To: {_who(m['to'])}")
    if m["cc"]:
        parts.append(f"Cc: {_who(m['cc'])}")
    if clean_subject(m["subject"]) != m["subject"]:
        parts.append(m["subject"])  # show "RE: ..." etc. when it differs from the thread title
    return " · ".join(parts)


def _settled(path, now):
    latest = os.path.getmtime(path)
    if os.path.isdir(path):
        for dirpath, _, names in os.walk(path):
            for n in names:
                latest = max(latest, os.path.getmtime(os.path.join(dirpath, n)))
    return now - latest >= SETTLE_SECONDS


def _registry(proj):
    path = os.path.join(proj["path"], FOLDER, REGISTRY)
    try:
        with open(path, encoding="utf-8") as f:
            return path, json.load(f)
    except (OSError, ValueError):
        return path, {}


def flag(proj, name, value=None):
    """Read (value None) or set a small flag kept with the project's email registry."""
    reg_path, reg = _registry(proj)
    if value is None:
        return reg.get("flags", {}).get(name)
    reg.setdefault("flags", {})[name] = value
    os.makedirs(os.path.dirname(reg_path), exist_ok=True)
    write_atomic(reg_path, json.dumps(reg, indent=1))
    return value


def known_ids(proj):
    """Message-IDs already recorded in this project."""
    return set(_registry(proj)[1].get("messages", []))


def record_messages(store, proj, messages):
    """Add emails to the project's conversations (one Discussion per thread), skipping ones already
    recorded. Returns {thread key: [new messages]}."""
    reg_path, reg = _registry(proj)
    seen = set(reg.get("messages", []))
    threads = reg.get("threads", {})
    by_email = {c["email"].strip().lower(): c["id"] for c in store.items(proj, "collaborators") if c["email"]}
    new = {}
    for m in messages:
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        new.setdefault(thread_key(m["subject"]), []).append(m)

    discussions = {d["id"]: d for d in store.items(proj, "discussions")}
    for key, msgs in new.items():
        msgs.sort(key=lambda m: m["when"] or datetime.min)
        lines = [_line(m) for m in msgs]
        existing = discussions.get(threads.get(key, ""))
        if existing:
            all_lines = sorted(set(existing["summary"].splitlines()) | set(lines))
            store.save_item(proj, "discussions", {"summary": "\n".join(all_lines)}, existing=existing)
        else:
            people = [p for m in msgs for p in m["from"] + m["to"] + m["cc"]]
            collaborator = next((by_email[a] for _, a in people if a in by_email), "")
            first = next((m["when"] for m in msgs if m["when"]), None)
            did = store.save_item(proj, "discussions", {
                "topic": "Email: " + clean_subject(msgs[0]["subject"]),
                "date": (first or datetime.now()).date().isoformat(),
                "collaborator_id": collaborator,
                "summary": "\n".join(lines), "follow_ups": "",
            })
            threads[key] = did
    os.makedirs(os.path.dirname(reg_path), exist_ok=True)
    write_atomic(reg_path, json.dumps({**reg, "messages": sorted(seen), "threads": threads}, indent=1))
    return new


def import_project(store, proj, delete=True, now=None):
    """Import new emails from the project's Correspondence folder. Returns a summary dict."""
    folder = os.path.join(proj["path"], FOLDER)
    files = _exports(folder)
    result = {"emails": 0, "threads": 0, "files": 0, "errors": []}
    if not files:
        return result
    messages, done_files = [], []
    now = now if now is not None else datetime.now().timestamp()
    for path in files:
        if not _settled(path, now):
            result["waiting"] = result.get("waiting", 0) + 1
            continue  # still being written; read it next time
        try:
            found = read_messages(path)
        except Exception as e:  # unreadable file: leave it for next time
            result["errors"].append(f"{os.path.basename(path)}: {e}")
            continue
        if not found:
            result["errors"].append(f"{os.path.basename(path)}: no emails found in it")
            continue
        messages += found
        done_files.append(path)

    new = record_messages(store, proj, messages)
    result["threads"] = len(new)
    result["emails"] = sum(len(v) for v in new.values())
    if delete:
        for path in done_files:
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    result["files"] = len(done_files)
    if result["emails"]:
        n, t = result["emails"], result["threads"]
        store.log(proj, f"Imported {n} email{'s' if n != 1 else ''} ({t} conversation{'s' if t != 1 else ''}) from {FOLDER}",
                  "discussion")
    return result
