"""Project template: the folders and starter files every new project begins with.

The template lives in your first project folder as `_Project template`, so you can change it in
Dropbox and both apps (desktop and phone) use the same one. The desktop app creates it from the
built-in default (research_tracker/project_template) when it's missing.

Copying never overwrites: only what's missing is added. In text files the placeholders
{{title}}, {{key}}, {{date}} and {{name}} are filled in. A file `X.link` holding a folder path
becomes a link named X to that folder (made by the desktop app; the phone copies the .link file
and the desktop app turns it into the link later).
"""
import os
import shutil
from datetime import date

FOLDER = "_Project template"
ABOUT = "_About this template.md"
DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project_template")
TEXT_EXT = (".md", ".txt")  # same list in mobile/repo.js
SKIP = {".keep", ".ds_store", "thumbs.db", "desktop.ini"}
OLD = 946684800  # 2000-01-01: default files look old, so new projects don't show up as unlogged work


def path(store):
    return os.path.join(store.roots[0], FOLDER)


def ensure(store):
    """Create the template from the built-in default if the folder doesn't exist. Returns its path."""
    if not store.roots:
        return None
    target = path(store)
    if os.path.exists(target) or not os.path.isdir(store.roots[0]):
        return target
    tmp = target + ".partial"
    shutil.rmtree(tmp, ignore_errors=True)
    for dirpath, dirnames, filenames in os.walk(DEFAULT):
        dirnames.sort()
        rel = os.path.relpath(dirpath, DEFAULT)
        os.makedirs(os.path.join(tmp, rel), exist_ok=True)
        for n in filenames:
            if n.lower() in SKIP:
                continue
            dest = os.path.join(tmp, rel, n)
            shutil.copyfile(os.path.join(dirpath, n), dest)
            os.utime(dest, (OLD, OLD))
    os.replace(tmp, target)
    return target


def fill(text, values):
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def values_for(proj, name=""):
    created = (proj.get("created") or "")[:10] or date.today().isoformat()
    return {"title": proj["title"], "key": proj["key"], "date": created, "name": name or ""}


def missing(store, proj):
    """Template entries (relative paths) this project doesn't have yet."""
    return [rel for rel, _ in _walk(path(store))
            if not os.path.lexists(os.path.join(proj["path"], _dest_name(rel)))
            and not os.path.lexists(os.path.join(proj["path"], rel))]


def apply(store, proj, name=""):
    """Add whatever this project is missing from the template. Returns what was added."""
    src = path(store)
    values = values_for(proj, name)
    added = []
    for rel, is_dir in _walk(src):
        source = os.path.join(src, rel)
        if rel.endswith(".link"):
            if make_link(proj["path"], rel, fill(_read(source), values)):
                added.append(_dest_name(rel))
            continue
        dest = os.path.join(proj["path"], rel)
        if os.path.lexists(dest):
            continue
        if is_dir:
            os.makedirs(dest, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if rel.lower().endswith(TEXT_EXT):
                with open(dest, "w", encoding="utf-8", newline="") as f:
                    f.write(fill(_read(source), values))
            else:
                shutil.copyfile(source, dest)
            st = os.stat(source)
            os.utime(dest, (st.st_atime, st.st_mtime))  # keep the template's date: not new work
        added.append(rel)
    return added


def resolve_links(proj):
    """Turn X.link files at the top of a project (copied by the phone) into links. Returns names made."""
    made = []
    try:
        names = os.listdir(proj["path"])
    except OSError:
        return made
    for n in names:
        if n.endswith(".link") and os.path.isfile(os.path.join(proj["path"], n)):
            target = _read(os.path.join(proj["path"], n))
            if make_link(proj["path"], n, target):
                made.append(n[:-5])
            if os.path.lexists(os.path.join(proj["path"], n[:-5])):
                os.remove(os.path.join(proj["path"], n))
    return made


def make_link(folder, rel, target):
    """Create folder/<rel minus .link> as a link to `target` (a folder path, ~ allowed). Only on Mac/Linux."""
    target = os.path.expanduser(target.strip().splitlines()[0].strip() if target.strip() else "")
    link = os.path.join(folder, _dest_name(rel))
    if not target or os.name == "nt" or os.path.lexists(link):
        return False
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink(target, link)
    return True


def _dest_name(rel):
    return rel[:-5] if rel.endswith(".link") else rel


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _walk(src):
    """(relative path, is folder) for everything in the template, parents first."""
    out = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        rel_dir = os.path.relpath(dirpath, src)
        for d in dirnames:
            out.append((os.path.normpath(os.path.join(rel_dir, d)), True))
        for n in sorted(filenames):
            if n.lower() in SKIP or n.startswith(".") or (rel_dir == "." and n == ABOUT):
                continue
            out.append((os.path.normpath(os.path.join(rel_dir, n)), False))
    return out

