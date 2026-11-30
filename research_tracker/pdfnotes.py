"""Your highlights and comments in PDFs, copied into the project's lab notebook.

When a PDF in a project folder is saved (Preview, Acrobat and most readers save the file when you
highlight or comment), the desktop app reads its annotations and appends the new ones to that
day's reading notes in the lab notebook:

    07_SRED_documentation/records/lab_notebook/YYYY-MM-DD_reading-notes.md

(or `Reading notes/YYYY-MM-DD_reading-notes.md` in projects without a lab notebook folder).
Each note is filed under the day it was made (the annotation's own date when the reader records
one). The app only ever appends to these files, so you can add your own thoughts in them. Notes
already copied are remembered in activity/pdf-notes.json, so nothing is copied twice.
"""
import hashlib
import json
import os
import re
from datetime import datetime

from .store import write_atomic

STATE = "pdf-notes.json"            # in the project's activity folder
LAB_NOTEBOOK = os.path.join("07_SRED_documentation", "records", "lab_notebook")
FALLBACK = "Reading notes"
KINDS = {"/Highlight": "Highlight", "/Underline": "Underline", "/StrikeOut": "Strike-through",
         "/Squiggly": "Underline", "/Text": "Note", "/FreeText": "Comment", "/Ink": "Drawing"}
MARKUP = {"/Highlight", "/Underline", "/StrikeOut", "/Squiggly"}


def _pdf_date(value):
    """PDF date ("D:20261201091400-05'00'") -> local naive datetime, or None."""
    m = re.match(r"D?:?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+-])?(\d{2})?'?(\d{2})?", str(value or ""))
    if not m:
        return None
    y, mo, d, h, mi, s = (int(m.group(i) or default) for i, default in zip(range(1, 7), (0, 1, 1, 0, 0, 0)))
    try:
        t = datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None
    if m.group(7) in ("Z", "z", "+", "-"):
        from datetime import timedelta, timezone
        off = timedelta(hours=int(m.group(8) or 0), minutes=int(m.group(9) or 0))
        tz = timezone(-off if m.group(7) == "-" else off) if m.group(7) in "+-" else timezone.utc
        t = t.replace(tzinfo=tz).astimezone().replace(tzinfo=None)
    return t


def _text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _quads(annot):
    q = annot.get("/QuadPoints")
    if not q:
        r = annot.get("/Rect")
        return [(float(r[0]), float(r[1]), float(r[2]), float(r[3]))] if r else []
    q = [float(v) for v in q]
    out = []
    for i in range(0, len(q) - 7, 8):
        xs, ys = q[i:i + 8:2], q[i + 1:i + 8:2]
        out.append((min(xs), min(ys), max(xs), max(ys)))
    return out


def _page_words(page):
    """[(x, y, word)] for the page's text, with approximate positions."""
    words = []

    def visit(text, cm, tm, font, size):
        if not text or not text.strip():
            return
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        scale = abs(tm[0] * cm[0]) or 1
        char_w = (size or 10) * scale * 0.5
        for m in re.finditer(r"\S+", text):
            mid = x + (m.start() + len(m.group()) / 2) * char_w
            words.append((mid, y, m.group()))

    try:
        page.extract_text(visitor_text=visit)
    except Exception:
        return []
    return words


def _covered_text(words, quads, slack=3):
    """The words whose position falls inside the highlighted areas, in reading order."""
    return " ".join(w for x, y, w in words
                    if any(x0 - slack <= x <= x1 + slack and y0 - slack <= y <= y1 + slack for x0, y0, x1, y1 in quads))


def read_annotations(path):
    """[{key, page, kind, quote, comment, when}] for the notes in a PDF."""
    from pypdf import PdfReader
    reader = PdfReader(path)
    out = []
    for n, page in enumerate(reader.pages, 1):
        annots = page.get("/Annots")
        if not annots:
            continue
        words = None
        for ref in annots:
            try:
                a = ref.get_object()
            except Exception:
                continue
            sub = a.get("/Subtype")
            if sub not in KINDS:
                continue
            comment = _text(a.get("/Contents"))
            quote = ""
            if sub in MARKUP:
                if words is None:
                    words = _page_words(page)
                quote = _covered_text(words, _quads(a))
                if comment and comment == quote:
                    comment = ""  # some readers store the highlighted text as the comment
            # A comment in a pop-up attached to the highlight
            popup = a.get("/Popup")
            if not comment and popup is not None:
                try:
                    comment = _text(popup.get_object().get("/Contents"))
                except Exception:
                    pass
            if not quote and not comment:
                continue
            when = _pdf_date(a.get("/M")) or _pdf_date(a.get("/CreationDate"))
            rect = [round(float(v)) for v in (a.get("/Rect") or [])]
            key = hashlib.sha1(json.dumps([n, str(sub), rect, quote, comment]).encode()).hexdigest()[:16]
            out.append({"key": key, "page": n, "kind": KINDS[sub], "quote": quote, "comment": comment, "when": when})
    return out


def notebook_folder(proj):
    lab = os.path.join(proj["path"], LAB_NOTEBOOK)
    return lab if os.path.isdir(lab) else os.path.join(proj["path"], FALLBACK)


def _state_path(proj):
    return os.path.join(proj["path"], "activity", STATE)


def _load(proj):
    try:
        with open(_state_path(proj), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _line(note):
    when = note["when"].strftime("%H:%M ") if note["when"] else ""
    head = f"- {when}{note['kind']}, p. {note['page']}"
    if note["quote"]:
        head += f': "{note["quote"]}"'
    lines = [head]
    if note["comment"]:
        lines.append(f"  - {'Comment: ' if note['quote'] else ''}{note['comment']}")
    return "\n".join(lines)


def capture(proj, rel, now=None):
    """Copy new notes from the PDF at `rel` (relative to the project) into the reading notes.
    Returns the number of notes added."""
    now = now or datetime.now()
    path = os.path.join(proj["path"], rel)
    try:
        notes = read_annotations(path)
    except Exception:
        return 0  # unreadable or half-written PDF: try again at its next save
    state = _load(proj)
    seen = set(state.get(rel, []))
    new = [n for n in notes if n["key"] not in seen]
    if not new:
        return 0
    by_day = {}
    for n in new:
        by_day.setdefault((n["when"] or now).date().isoformat(), []).append(n)
    folder = notebook_folder(proj)
    os.makedirs(folder, exist_ok=True)
    for day, items in sorted(by_day.items()):
        items.sort(key=lambda n: (n["page"], n["when"] or now))
        file = os.path.join(folder, f"{day}_reading-notes.md")
        section = f"\n## {os.path.basename(rel)}\n*`{rel}`, notes copied {now:%Y-%m-%d %H:%M}*\n\n" + \
                  "\n".join(_line(n) for n in items) + "\n"
        if not os.path.exists(file):
            section = (f"# {day} — Reading notes\n\n*Highlights and comments from PDFs in this project, copied by "
                       "Research Tracker. It only adds to this file, so add your own thoughts freely.*\n") + section
        with open(file, "a", encoding="utf-8") as f:
            f.write(section)
    state[rel] = sorted(seen | {n["key"] for n in notes})
    os.makedirs(os.path.dirname(_state_path(proj)), exist_ok=True)
    write_atomic(_state_path(proj), json.dumps(state, indent=1, sort_keys=True))
    return len(new)
