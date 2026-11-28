"""Quick notes captured on a phone (or anywhere) as plain text files.

Create a .txt or .md file in an `Inbox` folder, either the one at the top of
your projects folder or one inside a project, using the Dropbox phone app or
any notes app that saves to Dropbox. Starting the note with a keyword such as
`todo:` or `paper:` suggests where it should be filed. The desktop app lists
the notes and files each one with a click; filing deletes the note.
"""
import os
import re
from datetime import datetime

INBOX = "Inbox"
NOTE_EXTS = (".txt", ".md")
HELP_FILE = "_How to add notes from your phone.txt"

# keyword → (destination, extra prefill)
PREFIXES = {
    "todo": ("actions", {}), "task": ("actions", {}),
    "q": ("actions", {"kind": "question"}), "question": ("actions", {"kind": "question"}),
    "paper": ("papers", {}), "ref": ("papers", {}), "read": ("papers", {}),
    "hyp": ("hypotheses", {}), "hypothesis": ("hypotheses", {}),
    "idea": ("project", {}), "project": ("project", {}),
    "met": ("discussions", {}), "meeting": ("discussions", {}), "call": ("discussions", {}),
    "discussion": ("discussions", {}), "chat": ("discussions", {}),
    "log": ("log", {}), "did": ("log", {}), "note": ("log", {}),
    "data": ("datasets", {}), "dataset": ("datasets", {}),
    "analysis": ("analyses", {}),
    "grant": ("opportunities", {"kind": "grant"}), "journal": ("opportunities", {"kind": "journal"}),
    "conference": ("opportunities", {"kind": "conference"}), "deadline": ("opportunities", {}),
}
PREFIX_RE = re.compile(r"^\s*(" + "|".join(sorted(PREFIXES, key=len, reverse=True)) + r")\s*:\s*(.*)$", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+[^\s\"<>.,;)])")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# The text field a note's body goes into, per destination.
BODY_FIELD = {
    "hypotheses": "rationale", "datasets": "notes", "analyses": "result", "papers": "notes",
    "collaborators": "notes", "discussions": "summary", "opportunities": "notes",
}

HELP_TEXT = """Add notes here from your phone, using the Dropbox app (+ › Create text file)
or any notes app that saves to Dropbox. Next time you open Research Tracker on your
computer, they appear in its Inbox for you to file into a project.

The first line is the title. Start it with a keyword to say what it is:

  todo: email Maria the protocol          → next action
  q: do we exclude prevalent MCI?         → open question
  paper: 10.1093/aje/kwab001              → paper (a DOI or a title)
  hyp: effect is stronger in women        → hypothesis
  met: call with Maria                    → discussion (rest of the note = what was discussed)
  idea: frailty and polypharmacy          → a brand-new research idea
  did: re-ran sensitivity analyses        → work log entry
  data: CIHI DAD, access approved         → dataset
  grant: CIHR Project Grant, due Feb 10   → venue or grant

Notes in a project's own Inbox folder are filed into that project.
"""


def ensure_inbox(folder):
    path = os.path.join(folder, INBOX)
    try:
        os.makedirs(path, exist_ok=True)
        help_path = os.path.join(path, HELP_FILE)
        if not os.path.exists(help_path):
            with open(help_path, "w", encoding="utf-8") as f:
                f.write(HELP_TEXT)
    except OSError:
        pass  # read-only shared folder


def parse_note(text, fallback_title=""):
    text = text.replace("\r\n", "\n").lstrip("﻿")
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    first = lines.pop(0).strip().lstrip("#").strip() if lines else ""
    dest, extra = None, {}
    m = PREFIX_RE.match(first)
    if m:
        dest, extra = PREFIXES[m.group(1).lower()]
        first = m.group(2).strip()
    body = "\n".join(lines).strip()
    if not first and body:  # "todo:" on its own line, title on the next
        first, _, body = body.partition("\n")
        first, body = first.strip(), body.strip()
    title = first or fallback_title
    doi = DOI_RE.search(first + " " + body)
    return {"title": title, "body": body, "dest": dest, "extra": dict(extra),
            "doi": doi.group(1) if doi else ""}


def list_notes(store):
    """All notes waiting in the top-level and per-project Inbox folders."""
    notes = []
    places = [(i, root, None) for i, root in enumerate(store.roots)]
    for p in store.projects():
        i = next((n for n, r in enumerate(store.roots)
                  if os.path.normpath(os.path.dirname(p["path"])) == os.path.normpath(r)), None)
        if i is not None:
            places.append((i, p["path"], p))
    for i, folder, proj in places:
        inbox = os.path.join(folder, INBOX)
        try:
            names = os.listdir(inbox)
        except OSError:
            continue
        for name in names:
            path = os.path.join(inbox, name)
            if name.startswith((".", "_")) or not name.lower().endswith(NOTE_EXTS) or not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as f:
                    raw = f.read()
            except OSError:
                continue
            text = raw.decode("utf-8", "replace")
            stem = os.path.splitext(name)[0]
            fallback = "" if re.match(r"^(untitled|text file|new text document|note)\b", stem, re.I) else stem
            note = parse_note(text, fallback)
            mtime = os.path.getmtime(path)
            note.update({
                "token": f"{i}:{os.path.relpath(path, store.roots[i])}",
                "path": path, "name": name, "project": proj,
                "date": datetime.fromtimestamp(mtime).date().isoformat(),
                "modified": mtime,
                "writable": os.access(inbox, os.W_OK),
            })
            if not note["title"] and not note["body"]:
                note["title"] = "(empty note)"
            notes.append(note)
    notes.sort(key=lambda n: n["modified"], reverse=True)
    return notes


def resolve(store, token):
    """Map a token back to a note's path, refusing anything outside an Inbox folder."""
    try:
        i, rel = (token or "").split(":", 1)
        root = store.roots[int(i)]
    except (ValueError, IndexError):
        return None
    path = os.path.realpath(os.path.join(root, rel))
    root_real = os.path.realpath(root)
    if not path.startswith(root_real + os.sep) or os.path.basename(os.path.dirname(path)) != INBOX:
        return None
    depth = len(os.path.relpath(path, root_real).split(os.sep))
    name = os.path.basename(path)
    if depth not in (2, 3) or name.startswith((".", "_")) or not name.lower().endswith(NOTE_EXTS):
        return None
    return path if os.path.isfile(path) else None


def find(store, token):
    path = resolve(store, token)
    return next((n for n in list_notes(store) if n["path"] == path), None) if path else None


def consume(store, token):
    """Delete a filed note. Dropbox keeps deleted files recoverable for a while."""
    path = resolve(store, token)
    if path:
        os.remove(path)
        return True
    return False


def prefill(note, dest):
    """Form values for filing `note` as a new item of type `dest`."""
    title, body = note["title"], note["body"]
    if dest == "project":
        return {"title": title, "summary": body}
    values = dict(note["extra"]) if note["dest"] == dest else {}
    if dest == "actions":
        values["text"] = title + (f": {body}" if body else "")
    elif dest == "papers":
        values["title"] = "" if note["doi"] and title.strip() == note["doi"] else title
        values["doi"] = note["doi"]
    elif dest == "discussions":
        values.update(topic=title, date=note["date"])
    elif dest == "hypotheses":
        values["statement"] = title
    elif dest == "datasets":
        values["name"] = title
    elif dest == "collaborators":
        values["name"] = title
    else:
        values["title" if dest == "analyses" else "name"] = title
    if dest in BODY_FIELD and body:
        values[BODY_FIELD[dest]] = body
    return values
