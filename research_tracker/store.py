"""File-based storage designed to live in a synced folder such as Dropbox.

Layout (one folder per project; share that folder to share the project):

    <root>/
      sleep-microbiome/
        project.md
        hypotheses/20261127-153012-a1b2-higher-diversity.md
        papers/...
        timeline/...

Every item is its own small Markdown file with front matter, so two people
adding things at the same time never touch the same file. Files Dropbox marks
as conflicted copies are skipped and reported instead of being loaded.
"""
import os
import re
import secrets
import unicodedata
from datetime import datetime

from .entities import ENTITIES, PROJECT_STATUSES, TIMELINE, Field

PROJECT_FILE = "project.md"
PROJECT_FIELDS = [
    Field("summary", "Summary", "textarea"),
    Field("objectives", "Objectives", "textarea"),
    Field("uncertainty", "Technological uncertainty (T661 line 242)", "textarea",
          help="What you didn't know and couldn't resolve with standard practice or existing knowledge."),
    Field("work_performed", "Work performed (T661 line 244)", "textarea",
          help="The systematic investigation: hypotheses tested, experiments/analyses run, results."),
    Field("advancements", "Advancements (T661 line 246)", "textarea",
          help="What new knowledge was gained, even if the result was negative."),
]
PROJECT_BODY = [f.name for f in PROJECT_FIELDS]
# Dropbox names conflicts "file (Jo Bloggs's conflicted copy 2026-11-27).md" or "file (Case Conflict).md".
CONFLICT_RE = re.compile(r"\((?:[^()]*conflicted copy[^()]*|case conflict(?: \d+)?)\)", re.I)
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")


def slugify(text, maxlen=40):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:maxlen].rstrip("-")


def new_id():
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def now():
    return datetime.now().isoformat(timespec="seconds")


def one_line(value):
    return re.sub(r"\s*\n\s*", " ", str(value)).strip()


# --------------------------------------------------------------------------- file format

def parse_doc(text, body_fields):
    """Return (front-matter dict, {field name: body text})."""
    text = text.replace("\r\n", "\n").lstrip("﻿")
    meta, body = {}, text
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if end is not None:
            for line in lines[1:end]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            body = "\n".join(lines[end + 1:])
    lookup = {}
    for f in body_fields:
        lookup[f.label.lower()] = f.name
        lookup[f.name.lower()] = f.name
    sections, current, buf = {}, None, []
    for line in body.split("\n"):
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m and m.group(1).lower() in lookup:
            if current:
                sections[current] = "\n".join(buf).strip()
            current, buf = lookup[m.group(1).lower()], []
        elif current:
            buf.append(line)
    if current:
        sections[current] = "\n".join(buf).strip()
    return meta, sections


def render_doc(meta, body_fields, values):
    out = ["---"]
    out += [f"{k}: {one_line(v)}" for k, v in meta.items()]
    out.append("---")
    for f in body_fields:
        text = (values.get(f.name) or "").strip()
        if text:
            out += ["", f"## {f.label}", text]
    return "\n".join(out) + "\n"


def write_atomic(path, text):
    tmp = os.path.join(os.path.dirname(path), f".~{os.path.basename(path)}.{secrets.token_hex(3)}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def decode(meta, sections, ent):
    item = {"id": meta.get("id", ""), "created": meta.get("created", ""), "updated": meta.get("updated", "")}
    for f in ent.fields:
        if f.type == "textarea":
            item[f.name] = sections.get(f.name, "")
        elif f.type == "checkbox":
            item[f.name] = meta.get(f.name, "").lower() in ("yes", "true", "1", "x")
        elif f.type == "number":
            try:
                item[f.name] = float(meta[f.name]) if meta.get(f.name) else None
            except ValueError:
                item[f.name] = None
        else:
            item[f.name] = meta.get(f.name, "")
    return item


def encode_meta(existing, values, ent):
    meta = dict(existing)
    for f in ent.fields:
        if f.type == "textarea" or f.name not in values:
            continue
        v = values[f.name]
        if f.type == "checkbox":
            v = "yes" if v else "no"
        elif v is None:
            v = ""
        elif f.type == "number":
            v = f"{v:g}"
        meta[f.name] = v
    return meta


# --------------------------------------------------------------------------- store

class Store:
    def __init__(self, roots, user=""):
        self.roots = [r for r in roots if r]
        self.user = user

    # ---- projects

    def blocked_roots(self):
        """Project folders that exist but this program isn't allowed to read (macOS privacy settings)."""
        out = []
        for root in self.roots:
            try:
                os.listdir(root)
            except PermissionError:
                out.append(root)
            except OSError:
                pass
        return out

    def projects(self):
        found = {}
        for root in self.roots:
            try:
                entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
            except OSError:
                continue
            for e in entries:
                if e.is_dir() and not e.name.startswith(".") and e.name not in found \
                        and os.path.isfile(os.path.join(e.path, PROJECT_FILE)):
                    found[e.name] = self._load_project(e.name, e.path)
        return list(found.values())

    def project(self, key):
        if not key or "/" in key or "\\" in key or key.startswith("."):
            return None
        for root in self.roots:
            path = os.path.join(root, key)
            if os.path.isfile(os.path.join(path, PROJECT_FILE)):
                return self._load_project(key, path)
        return None

    def _load_project(self, key, path):
        with open(os.path.join(path, PROJECT_FILE), encoding="utf-8") as f:
            meta, sections = parse_doc(f.read(), PROJECT_FIELDS)
        status = meta.get("status", "seed")
        return {
            "key": key, "path": path, "meta": meta,
            "title": meta.get("title") or key,
            "status": status if status in PROJECT_STATUSES else "seed",
            "tags": meta.get("tags", ""),
            "created": meta.get("created", ""),
            # When the project began (can be set earlier than when it was added to the app, "created").
            "started": (meta.get("started") or meta.get("created", ""))[:10],
            **{name: sections.get(name, "") for name in PROJECT_BODY},
            "sred": meta.get("sred", "").lower() in ("yes", "true", "1"),
            "writable": os.access(path, os.W_OK) and os.access(os.path.join(path, PROJECT_FILE), os.W_OK),
            "updated": self._last_modified(path),
        }

    @staticmethod
    def _last_modified(path):
        latest = 0.0
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for n in filenames:
                if n.endswith(".md"):
                    try:
                        latest = max(latest, os.path.getmtime(os.path.join(dirpath, n)))
                    except OSError:
                        pass
        return datetime.fromtimestamp(latest).isoformat(timespec="seconds") if latest else ""

    def candidate_folders(self):
        """Folders directly inside a project folder setting that aren't projects yet,
        e.g. existing projects from before you used Research Tracker."""
        known = {p["path"] for p in self.projects()}
        out = []
        for root in self.roots:
            try:
                entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
            except OSError:
                continue
            for e in entries:
                if (e.is_dir() and not e.name.startswith((".", "_")) and e.name.lower() != "inbox"
                        and e.path not in known and not os.path.isfile(os.path.join(e.path, PROJECT_FILE))):
                    out.append({"root": root, "name": e.name, "path": e.path})
        return out

    def adopt_folder(self, path, status):
        """Make an existing folder a project by adding only a project.md; nothing else changes."""
        target = os.path.join(path, PROJECT_FILE)
        if os.path.exists(target):
            return
        meta = {"title": os.path.basename(path), "status": status if status in PROJECT_STATUSES else "active",
                "tags": "", "created": now()}
        write_atomic(target, render_doc(meta, PROJECT_FIELDS, {"summary": ""}))

    def create_project(self, title, summary="", status="seed", tags=""):
        root = self.roots[0]
        base = slugify(title) or "project"
        key, n = base, 2
        while os.path.exists(os.path.join(root, key)):
            key, n = f"{base}-{n}", n + 1
        path = os.path.join(root, key)
        os.makedirs(path)
        meta = {"title": title, "status": status, "tags": tags, "created": now()}
        write_atomic(os.path.join(path, PROJECT_FILE), render_doc(meta, PROJECT_FIELDS, {"summary": summary}))
        return key

    def update_project(self, proj, **changes):
        meta = dict(proj["meta"])
        body = {name: changes.pop(name, proj.get(name, "")) for name in PROJECT_BODY}
        if "sred" in changes:
            changes["sred"] = "yes" if changes["sred"] else "no"
        meta.update(changes)
        meta.setdefault("created", now())
        meta["updated"] = now()
        write_atomic(os.path.join(proj["path"], PROJECT_FILE), render_doc(meta, PROJECT_FIELDS, body))

    def conflicts(self, proj):
        out = []
        for dirpath, dirnames, filenames in os.walk(proj["path"]):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            out += [os.path.relpath(os.path.join(dirpath, n), proj["path"])
                    for n in filenames if CONFLICT_RE.search(n)]
        return sorted(out)

    # ---- items

    @staticmethod
    def entity(key):
        return TIMELINE if key == "timeline" else ENTITIES[key]

    def _files(self, proj, ekey):
        folder = os.path.join(proj["path"], ekey)
        try:
            names = os.listdir(folder)
        except OSError:
            return []
        return [os.path.join(folder, n) for n in names
                if n.endswith(".md") and not n.startswith(".") and not CONFLICT_RE.search(n)]

    def items(self, proj, ekey):
        ent = self.entity(ekey)
        items = []
        for path in self._files(proj, ekey):
            try:
                with open(path, encoding="utf-8") as f:
                    meta, sections = parse_doc(f.read(), ent.body_fields())
            except (OSError, UnicodeDecodeError):
                continue
            if not meta.get("id") and not meta.get("created"):
                continue  # not one of ours (e.g. a note in an old project's own "Papers" folder)
            item = decode(meta, sections, ent)
            item["id"] = item["id"] or os.path.basename(path)[:-3]
            item["_path"] = path
            items.append(item)
        return ent.sort(items) if ent.sort else items

    def item(self, proj, ekey, iid):
        return next((i for i in self.items(proj, ekey) if i["id"] == iid), None)

    def save_item(self, proj, ekey, values, existing=None):
        ent = self.entity(ekey)
        if existing:
            with open(existing["_path"], encoding="utf-8") as f:
                meta, _ = parse_doc(f.read(), ent.body_fields())
            meta["updated"] = now()
            path = existing["_path"]
        else:
            iid = new_id()
            meta = {"id": iid, "created": now()}
            slug = slugify(str(values.get(ent.title_field) or ""), 30)
            folder = os.path.join(proj["path"], ekey)
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{iid}-{slug}.md" if slug else f"{iid}.md")
        meta = encode_meta(meta, values, ent)
        body = {f.name: values.get(f.name, existing.get(f.name, "") if existing else "") for f in ent.body_fields()}
        write_atomic(path, render_doc(meta, ent.body_fields(), body))
        return meta["id"]

    def amend_time_entry(self, proj, entry, changes, when=None):
        """Correct a time entry, appending what changed to its change history."""
        def show(v):
            return "(none)" if v in (None, "") else (f"{v:g}" if isinstance(v, float) else str(v).replace("\n", " "))
        diffs = [f"{k}: {show(entry.get(k))} → {show(v)}" for k, v in changes.items() if show(entry.get(k)) != show(v)]
        if not diffs:
            return False
        stamp = (when or datetime.now()).strftime("%Y-%m-%d %H:%M")
        line = f"{stamp} by {self.user or 'unknown'}: " + "; ".join(diffs)
        history = (entry.get("history") or "").strip()
        self.save_item(proj, "timeline", {**changes, "history": (history + "\n" if history else "") + line}, existing=entry)
        return True

    def delete_item(self, item):
        os.remove(item["_path"])

    # ---- timeline

    def log(self, proj, text, kind="change", auto=True, when=None, hours=None, **time):
        """Add a timeline entry. Work entries may carry activity, start, end and source."""
        values = {"date": when or datetime.now().date().isoformat(), "kind": kind, "by": self.user,
                  "hours": hours, "auto": auto, "text": text}
        values.update({k: v for k, v in time.items()
                       if k in ("activity", "start", "end", "source", "activity_by", "activity_why", "split_offer") and v})
        return self.save_item(proj, "timeline", values)
