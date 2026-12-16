"""Merging two projects that are really one, and checking projects against their folders.

merge(store, keep, other) moves everything Research Tracker keeps for `other` into `keep`: its
items (hypotheses, papers, discussions...), time entries (which keep their identity, so the Outlook
calendar flow is unaffected), Inbox notes, email history (so no email is logged twice), its Outlook
folder link and the earlier start date; empty project fields are filled from it. Then `other`'s
Dropbox folder, with your own files, is either moved into `keep`'s folder (as a subfolder named
after it) or set aside in `_Merged projects/` in its project folder. Nothing is deleted.
"""
import json
import os
import re
import shutil

from . import activity, mailimport
from .entities import ENTITIES
from .store import PROJECT_BODY, PROJECT_FILE, write_atomic

ASIDE = "_Merged projects"
MANAGED = list(ENTITIES) + ["timeline"]
DROP = {PROJECT_FILE, "_Overview.md", "sred-files.md"}  # regenerated or replaced by the kept project's


def _move_into(src_dir, dst_dir):
    """Move every file of src_dir into dst_dir (never overwriting); returns how many."""
    n = 0
    if not os.path.isdir(src_dir):
        return 0
    os.makedirs(dst_dir, exist_ok=True)
    for name in sorted(os.listdir(src_dir)):
        src = os.path.join(src_dir, name)
        dst = os.path.join(dst_dir, name)
        if os.path.isdir(src) and not os.path.islink(src):
            n += _move_into(src, dst)
            try:
                os.rmdir(src)
            except OSError:
                pass
            continue
        stem, ext = os.path.splitext(name)
        i = 2
        while os.path.lexists(dst):
            dst = os.path.join(dst_dir, f"{stem} ({i}){ext}")
            i += 1
        shutil.move(src, dst)
        n += 1
    try:
        os.rmdir(src_dir)
    except OSError:
        pass
    return n


def _merge_email_registry(keep, other):
    _, a = mailimport._registry(keep)
    path, _ = mailimport._registry(keep)
    _, b = mailimport._registry(other)
    if not b:
        return
    merged = {**a, "messages": sorted(set(a.get("messages", [])) | set(b.get("messages", []))),
              "threads": {**b.get("threads", {}), **a.get("threads", {})}}
    flags = {**b.get("flags", {}), **a.get("flags", {})}
    flags["timed"] = sorted(set(a.get("flags", {}).get("timed") or []) | set(b.get("flags", {}).get("timed") or []))
    merged["flags"] = flags
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, json.dumps(merged, indent=1))
    try:
        os.remove(os.path.join(other["path"], mailimport.FOLDER, mailimport.REGISTRY))
    except OSError:
        pass


def _merge_activity(keep, other):
    """The other project's file activity, under its folder's new place."""
    prefix = os.path.basename(other["path"]) + "/"
    events = activity.read_events(other, "2000-01-01")
    for e in events:
        if e.get("path"):
            e["path"] = prefix + e["path"]
        if e.get("repo"):
            e["repo"] = prefix + e["repo"]
    if events:
        activity.append_events(keep, events)
        activity.write_sessions(keep)
    shutil.rmtree(os.path.join(other["path"], activity.FOLDER), ignore_errors=True)


def own_files(proj):
    """Your own files in a project folder (what's not Research Tracker's)."""
    from .sred import project_files
    return [f["path"] for f in project_files(proj) if not f["path"].startswith(("Inbox/", "Log email/", "Correspondence/"))]


def merge(store, keep, other, move_files=True):
    """Merge `other` into `keep`. Returns a summary dict."""
    if keep["path"] == other["path"]:
        raise ValueError("A project can't be merged into itself.")
    summary = {"items": 0, "files": 0, "folder": ""}
    for ekey in MANAGED:
        summary["items"] += _move_into(os.path.join(other["path"], ekey), os.path.join(keep["path"], ekey))
    from .inbox import INBOX
    _move_into(os.path.join(other["path"], INBOX), os.path.join(keep["path"], INBOX))
    _merge_email_registry(keep, other)
    _merge_activity(keep, other)
    # Project fields: fill what's empty; the earlier start; the Outlook link.
    changes = {}
    for name in PROJECT_BODY:
        if not (keep.get(name) or "").strip() and (other.get(name) or "").strip():
            changes[name] = other[name]
    for f in ("tags",):
        if not keep.get(f) and other.get(f):
            changes[f] = other[f]
    starts = [s for s in (keep.get("started"), other.get("started")) if s]
    if starts and min(starts) != keep.get("started"):
        changes["started"] = min(starts)
    if not keep["meta"].get("outlook_folder") and other["meta"].get("outlook_folder"):
        changes["outlook_folder"] = other["meta"]["outlook_folder"]
    if other.get("sred") and not keep.get("sred"):
        changes["sred"] = True
    if changes:
        store.update_project(keep, **changes)
    # The other folder: remove its project file (so it's no longer a project), then move it.
    try:
        os.remove(os.path.join(other["path"], PROJECT_FILE))
    except OSError:
        pass
    for name in DROP:
        try:
            os.remove(os.path.join(other["path"], name))
        except OSError:
            pass
    base = os.path.basename(other["path"])
    if move_files:
        summary["files"] = _move_into(other["path"], os.path.join(keep["path"], base))
        summary["folder"] = os.path.join(os.path.basename(keep["path"]), base)
    else:
        aside = os.path.join(os.path.dirname(other["path"]), ASIDE)
        os.makedirs(aside, exist_ok=True)
        target = os.path.join(aside, base)
        i = 2
        while os.path.exists(target):
            target = os.path.join(aside, f"{base} ({i})")
            i += 1
        shutil.move(other["path"], target)
        summary["folder"] = os.path.relpath(target, os.path.dirname(os.path.dirname(target)))
    store.log(store.project(keep["key"]) or keep,
              f"Merged project \u201c{other['title']}\u201d into this one ({summary['items']} records"
              + (f"; its files are in {summary['folder']}" if summary["folder"] else "") + ")", "milestone")
    return summary


# --------------------------------------------------------------------------- checking

STOP = {"and", "the", "of", "for", "in", "on", "a", "an", "to", "with", "de", "da", "do", "e", "study", "project"}


def _words(text):
    words = {w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in STOP and not w.isdigit()}
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in words}  # platelets = platelet


def likely_duplicates(projects):
    """[(a, b, shared words)] pairs of projects whose names share at least two words (or one, if that's all)."""
    out = []
    for i, a in enumerate(projects):
        wa = _words(a["title"]) | _words(os.path.basename(a["path"]))
        for b in projects[i + 1:]:
            wb = _words(b["title"]) | _words(os.path.basename(b["path"]))
            shared = wa & wb
            if len(shared) >= 2 or (shared and min(len(wa), len(wb)) == 1):
                out.append((a, b, sorted(shared)))
    return out
