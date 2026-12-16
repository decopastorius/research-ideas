"""Record file activity in project folders, so time entries can be backed by evidence.

The desktop app checks each current project folder every 15 minutes while it runs (published and
parked ones every 3 hours):

* every file you save (documents, code, data notes...) is recorded with its save time;
* opening a Word, Excel or PowerPoint document is recorded too (from the "~$" lock file Office
  keeps while it's open), even if you don't save it;
* every commit in a git repository inside the project is recorded with its time and message.

Only names, times and commit messages are recorded, never contents. Events are appended to
<project>/activity/YYYY-MM.jsonl (one writer: this computer), and grouped into work sessions in
<project>/activity/sessions.json, which both apps read:

* a session that overlaps a time entry is that entry's evidence;
* a session with no time entry is offered as a prompt ("log this work?").

Folders the app manages (its sections, timeline, Inbox, SR&ED, activity...) are ignored, as are
hidden files, temporary files and typical tool folders (.git internals, node_modules, ...).
"""
import json
import os
import subprocess
import threading
import time
from datetime import date, datetime, timedelta

from .entities import ENTITIES
from .store import write_atomic

FOLDER = "activity"
SESSIONS = "sessions.json"
DISMISSED = "dismissed"
GAP_MINUTES = 60          # saves further apart than this start a new session
TOLERANCE_MINUTES = 15    # how far outside a time entry a save still counts as part of it
PROMPT_AFTER_MINUTES = 30  # don't ask about a session until it has been quiet this long
SESSION_DAYS = 60
CURRENT_EVERY = 15 * 60    # how often current projects are checked (saves in between keep only their last time)
OLD_EVERY = 3 * 3600       # published or parked projects
OLD_STAGES = ("published", "parked")
BACKFILL_FILE_DAYS = 7     # files that appear (first look, copied in) count only if saved this recently
BACKFILL_COMMIT_DAYS = 60

APP_DIRS = set(ENTITIES) | {"timeline", "inbox", "sr&ed", FOLDER, "correspondence", "log email"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".rproj.user", "renv", ".venv", "venv", ".ipynb_checkpoints",
             ".pytest_cache", ".mypy_cache", ".idea", ".vscode"}
GENERATED = "research tracker"  # where the app writes SR&ED documents inside your own SR&ED folder
SKIP_FILES = {"project.md", "_overview.md", "sred-files.md", ".ds_store", "thumbs.db", "desktop.ini"}


def _iso(ts):
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _skip_file(name):
    low = name.lower()
    return (low.startswith((".", "~$", ".~")) or low in SKIP_FILES or low.endswith((".tmp", ".swp", ".lock", "~"))
            or "conflicted copy" in low
            or low.endswith(("_work-log.md", "_reading-notes.md")))  # written by the app into the lab notebook


def scan_files(path):
    """{relative path: mtime} for your own files in a project folder."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(path):
        rel_dir = os.path.relpath(dirpath, path)
        keep = []
        for d in dirnames:
            low = d.lower()
            if low.startswith(".") or low in SKIP_DIRS or (rel_dir == "." and low in APP_DIRS) or low == GENERATED:
                continue
            keep.append(d)
        dirnames[:] = keep
        for n in filenames:
            if n.startswith("~$"):
                # Word, Excel and PowerPoint keep a "~$" lock file next to a document while it's open:
                # record the opening even if nothing gets saved.
                doc = office_document(n, filenames)
                if doc:
                    try:
                        out[OPEN + os.path.normpath(os.path.join(rel_dir, doc)).replace(os.sep, "/")] = \
                            os.path.getmtime(os.path.join(dirpath, n))
                    except OSError:
                        pass
                continue
            if _skip_file(n):
                continue
            full = os.path.join(dirpath, n)
            try:
                out[os.path.normpath(os.path.join(rel_dir, n)).replace(os.sep, "/")] = os.path.getmtime(full)
            except OSError:
                pass
    for link in linked_repos(path):
        # Code repository linked into the project (e.g. 04_code -> ~/Code/...): only the files git
        # knows about or would add, so ignored outputs and data links are never looked at.
        for rel in git_files(os.path.join(path, link)):
            if _skip_file(os.path.basename(rel)):
                continue
            try:
                out[f"{link}/{rel}"] = os.path.getmtime(os.path.join(path, link, rel))
            except OSError:
                pass
    return out


OPEN = "open:"  # scan key prefix for "this document is open" (see office_document)


def office_document(lock, names):
    """The document an Office lock file belongs to. Word shortens long names by replacing their
    first two characters with "~$" ("~$ft methods.docx" for "Draft methods.docx"); Excel keeps the
    whole name ("~$Data.xlsx")."""
    rest = lock[2:]
    for n in names:
        if not n.startswith("~$") and (n == rest or (len(n) == len(lock) and n[2:] == rest)):
            return n
    return None


def linked_repos(path):
    """Links at the top of a project folder that point to a git repository (e.g. 04_code)."""
    out = []
    try:
        entries = sorted(os.scandir(path), key=lambda e: e.name)
    except OSError:
        return out
    for e in entries:
        if e.is_symlink() and os.path.isdir(os.path.join(e.path, ".git")):
            out.append(e.name)
    return out


def git_files(repo_path):
    """Files in a repository that git tracks or would track (not ignored); [] if git isn't available."""
    try:
        r = subprocess.run(["git", "-C", repo_path, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [p for p in r.stdout.split("\0") if p] if r.returncode == 0 else []


def find_repos(path):
    """Git repositories inside a project folder (relative paths, '.' for the folder itself)."""
    repos = []
    for dirpath, dirnames, _ in os.walk(path):
        if ".git" in dirnames or os.path.isfile(os.path.join(dirpath, ".git")):
            repos.append(os.path.relpath(dirpath, path).replace(os.sep, "/"))
        rel_dir = os.path.relpath(dirpath, path)
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in SKIP_DIRS
                       and not (rel_dir == "." and d.lower() in APP_DIRS)]
    return repos + linked_repos(path)  # os.walk doesn't enter links


def git_ignored(repo_path, rel):
    """Whether git ignores this file in the repository (outputs, data links...)."""
    try:
        r = subprocess.run(["git", "-C", repo_path, "check-ignore", "-q", "--", rel], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return True
    return r.returncode == 0


def git_commits(repo_path, since_days):
    """[(iso time, short hash, subject)] of commits in the last `since_days` days; [] if git isn't available."""
    try:
        r = subprocess.run(["git", "-C", repo_path, "log", f"--since={since_days} days ago", "--all",
                            "--format=%h%x1f%aI%x1f%s"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if r.returncode != 0:
        return []
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 3:
            try:
                when = datetime.fromisoformat(parts[1]).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
            except ValueError:
                continue
            out.append((when, parts[0], parts[2]))
    return out


# --------------------------------------------------------------------------- the log

def _log_path(proj, month):
    return os.path.join(proj["path"], FOLDER, f"{month}.jsonl")


def append_events(proj, events):
    by_month = {}
    for e in events:
        by_month.setdefault(e["t"][:7], []).append(e)
    for month, evs in by_month.items():
        path = _log_path(proj, month)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            for e in sorted(evs, key=lambda e: e["t"]):
                f.write(json.dumps(e, ensure_ascii=False) + "\n")


def read_events(proj, since_iso):
    out = []
    folder = os.path.join(proj["path"], FOLDER)
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".jsonl") and n[:7] >= since_iso[:7])
    except OSError:
        return []
    for n in names:
        with open(os.path.join(folder, n), encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("t", "") >= since_iso:
                    out.append(e)
    return sorted(out, key=lambda e: e["t"])


# --------------------------------------------------------------------------- scanning

class Watcher:
    """Remembers what it has seen (on this computer, outside Dropbox) and logs what changed."""

    def __init__(self, state_path):
        self.state_path = state_path
        try:
            with open(state_path, encoding="utf-8") as f:
                self.state = json.load(f)
        except (OSError, ValueError):
            self.state = {}
        self.last_scan = {}  # project path -> when it was last checked (this run)

    def save(self):
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        write_atomic(self.state_path, json.dumps(self.state))

    def scan_project(self, proj, now=None, store=None):
        """Log new saves and commits in one project; returns the number of new events."""
        now = now or time.time()
        from . import template
        template.resolve_links(proj)  # links copied from the template on the phone
        st = self.state.setdefault(proj["path"], {})
        files = scan_files(proj["path"])
        looked_before = "files" in st
        old = st.get("files", {})
        events = []
        cutoff = now - BACKFILL_FILE_DAYS * 86400
        for rel, mtime in files.items():
            prev = old.get(rel)
            # A file that appears with an old date was copied or linked in (a template file, a newly
            # linked code folder), not worked on: only recent ones count.
            if (prev is None and mtime >= cutoff) or (prev is not None and mtime > prev + 1):
                if mtime <= now + 60:
                    if rel.startswith(OPEN):
                        events.append({"t": _iso(mtime), "kind": "file", "path": rel[len(OPEN):], "opened": True})
                    elif prev is None and looked_before:  # not there at the last check: a new file
                        events.append({"t": _iso(mtime), "kind": "file", "path": rel, "new": True})
                    else:
                        events.append({"t": _iso(mtime), "kind": "file", "path": rel})
        st["files"] = files
        seen = set(st.get("commits", []))
        for repo in find_repos(proj["path"]):
            for when, short, subject in git_commits(os.path.join(proj["path"], repo), BACKFILL_COMMIT_DAYS):
                key = f"{repo}:{short}"
                if key not in seen:
                    seen.add(key)
                    events.append({"t": when, "kind": "commit", "repo": repo, "hash": short, "msg": subject})
        st["commits"] = sorted(seen)[-5000:]
        if events:
            append_events(proj, events)
            from . import pdfnotes  # highlights and comments in saved PDFs -> lab notebook
            for e in events:
                if e["kind"] == "file" and not e.get("opened") and e["path"].lower().endswith(".pdf"):
                    pdfnotes.capture(proj, e["path"])
        write_sessions(proj)
        if store is not None:
            from . import autolog, overlap, worklog
            autolog.apply(store, proj)  # sessions -> time entries, or into the entries that cover them
            overlap.reconcile(store, proj)
            from . import classify
            classify.apply(store, proj)  # suggest activities from the work recorded
            worklog.write_recent(store, proj)  # the day's work, with its files, into the lab notebook
        return len(events)

    def record_changes(self, store, paths, now=None):
        """Record saves reported as they happen (livewatch.py), at each file's real save time.
        Returns the number of events recorded."""
        now = now or time.time()
        projects = [(os.path.realpath(p["path"]), p) for p in store.projects() if p["writable"]]
        links = {}
        for real, p in projects:
            for link in linked_repos(p["path"]):
                links[os.path.realpath(os.path.join(p["path"], link))] = (p, link)
        found = {}
        for path in paths:
            real = os.path.realpath(path)
            hit = None
            for repo, (p, link) in links.items():
                if real.startswith(repo + os.sep):
                    inner = os.path.relpath(real, repo)
                    if not inner.split(os.sep)[0] == ".git" and not git_ignored(repo, inner):
                        hit = (p, f"{link}/{inner}")
                    break
            if hit is None:
                for root, p in projects:
                    if real.startswith(root + os.sep):
                        hit = (p, os.path.relpath(real, root))
                        break
            if hit is None:
                continue
            p, rel = hit[0], hit[1].replace(os.sep, "/")
            parts = rel.split("/")
            if parts[0].lower() in APP_DIRS or any(x.startswith(".") or x.lower() in SKIP_DIRS or x.lower() == GENERATED
                                                    for x in parts[:-1]):
                continue
            name = parts[-1]
            key, opened = rel, False
            if name.startswith("~$"):  # an Office lock file: its document was opened
                try:
                    doc = office_document(name, os.listdir(os.path.dirname(real)))
                except OSError:
                    doc = None
                if not doc:
                    continue
                key, opened = OPEN + "/".join(parts[:-1] + [doc]), True
            elif _skip_file(name):
                continue
            try:
                mtime = os.path.getmtime(real)
            except OSError:
                continue  # deleted, or a temporary file already gone
            st = self.state.setdefault(p["path"], {})
            looked_before = "files" in st
            files = st.setdefault("files", {})
            prev = files.get(key)
            if prev is not None and mtime <= prev + 1:
                continue  # already recorded (several notices for one save)
            files[key] = mtime
            if mtime > now + 60 or (prev is None and mtime < now - BACKFILL_FILE_DAYS * 86400):
                continue  # moved or copied in with an old date: not work done now
            ev = {"t": _iso(mtime), "kind": "file", "path": key[len(OPEN):] if opened else key}
            if opened:
                ev["opened"] = True
            elif prev is None and looked_before:
                ev["new"] = True
            found.setdefault(p["path"], (p, []))[1].append(ev)
        for p, evs in found.values():
            append_events(p, evs)
            from . import pdfnotes
            for e in evs:
                if not e.get("opened") and e["path"].lower().endswith(".pdf"):
                    pdfnotes.capture(p, e["path"])
            write_sessions(p)
        if found:
            self.save()
        return sum(len(evs) for _, evs in found.values())

    def scan_all(self, store, now=None):
        """Scan the projects that are due: current ones every 15 minutes, old ones every 3 hours."""
        now = now or time.time()
        n, scanned = 0, False
        for proj in store.projects():
            if not proj["writable"]:
                continue
            every = OLD_EVERY if proj["status"] in OLD_STAGES else CURRENT_EVERY
            if now - self.last_scan.get(proj["path"], 0) < every:
                continue
            self.last_scan[proj["path"]] = now
            try:
                n += self.scan_project(proj, store=store)
            except OSError:
                continue
            scanned = True
        if scanned:
            self.save()
        return n


# --------------------------------------------------------------------------- sessions

def build_sessions(events):
    sessions, cur = [], None
    for e in events:
        t = datetime.fromisoformat(e["t"])
        if cur and (t - cur["_end"]) <= timedelta(minutes=GAP_MINUTES):
            cur["events"].append(e)
            cur["_end"] = t
        else:
            cur = {"id": e["t"].replace(":", "").replace("-", ""), "events": [e], "_start": t, "_end": t}
            sessions.append(cur)
    out = []
    for s in sessions:
        evs = s["events"]
        latest, flags, opened_at = {}, {}, {}
        for e in evs:  # one line per file: its last save in the session
            if e["kind"] == "file":
                latest[e["path"]] = e["t"]
                if e.get("new"):
                    flags.setdefault(e["path"], set()).add("new")
                if e.get("opened"):
                    flags.setdefault(e["path"], set()).add("opened")
                    opened_at.setdefault(e["path"], e["t"])  # when it was first opened in this session
                else:
                    flags.setdefault(e["path"], set()).add("saved")
        out.append({
            "id": s["id"], "date": s["_start"].date().isoformat(),
            "start": s["_start"].isoformat(timespec="seconds"), "end": s["_end"].isoformat(timespec="seconds"),
            "files": [_file(p, t, flags.get(p, set()), opened_at.get(p)) for p, t in sorted(latest.items(), key=lambda x: x[1])],
            "commits": [{"t": e["t"], "repo": e["repo"], "hash": e["hash"], "msg": e["msg"]} for e in evs if e["kind"] == "commit"],
        })
    return out


def _file(path, t, flags, opened_at=None):
    f = {"path": path, "t": t}
    if "new" in flags:
        f["new"] = True
    elif "saved" not in flags:
        f["opened"] = True  # opened (Office) but not saved
    if opened_at:
        f["opened_at"] = opened_at  # when an Office document was opened (it may also have been saved later)
    return f


def write_sessions(proj, today=None):
    since = ((today or date.today()) - timedelta(days=SESSION_DAYS)).isoformat()
    sessions = build_sessions(read_events(proj, since))
    path = os.path.join(proj["path"], FOLDER, SESSIONS)
    text = json.dumps({"sessions": sessions}, ensure_ascii=False, indent=1)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, text)


def load_sessions(proj):
    try:
        with open(os.path.join(proj["path"], FOLDER, SESSIONS), encoding="utf-8") as f:
            return json.load(f).get("sessions", [])
    except (OSError, ValueError):
        return []


def suggested_times(session):
    """(start, end) "HH:MM" for logging a session: rounded out to the quarter hour, at least 15 minutes."""
    lo, hi = datetime.fromisoformat(session["start"]), datetime.fromisoformat(session["end"])
    lo = lo.replace(minute=lo.minute - lo.minute % 15, second=0)
    hi = hi.replace(second=0) + timedelta(minutes=(15 - hi.minute % 15) % 15)
    if hi <= lo:
        hi = lo + timedelta(minutes=15)
    if hi.date() != lo.date():
        hi = lo.replace(hour=23, minute=59)
    return lo.strftime("%H:%M"), hi.strftime("%H:%M")


def describe(session, n=4):
    """A short description of what was worked on, for prefilling a time entry."""
    names = [f["path"].rsplit("/", 1)[-1] for f in session["files"]]
    msgs = [c["msg"] for c in session["commits"]]
    parts = []
    read = [x for x in names if x.lower().endswith(".pdf")]
    names = [x for x in names if not x.lower().endswith(".pdf")]
    if read:
        parts.append("Read " + ", ".join(read[:n]) + (f" (+{len(read) - n} more)" if len(read) > n else ""))
    if names:
        parts.append("Worked on " + ", ".join(names[:n]) + (f" (+{len(names) - n} more)" if len(names) > n else ""))
    if msgs:
        parts.append("commits: " + "; ".join(msgs[:3]))
    return "; ".join(parts) or "Work"


def dismissed(proj):
    try:
        return {os.path.splitext(n)[0] for n in os.listdir(os.path.join(proj["path"], FOLDER, DISMISSED))}
    except OSError:
        return set()


def dismiss(proj, session_id):
    folder = os.path.join(proj["path"], FOLDER, DISMISSED)
    os.makedirs(folder, exist_ok=True)
    write_atomic(os.path.join(folder, f"{session_id}.txt"), f"Dismissed {datetime.now():%Y-%m-%d %H:%M}\n")


# --------------------------------------------------------------------------- matching to time entries

def entry_window(entry):
    """(start, end) datetimes of a time entry, or None if it has no times."""
    if not entry.get("start"):
        return None
    try:
        start = datetime.fromisoformat(f"{entry['date']}T{entry['start']}")
        if entry.get("end"):
            end = datetime.fromisoformat(f"{entry['date']}T{entry['end']}")
        elif entry.get("hours"):
            end = start + timedelta(minutes=round(entry["hours"] * 60))
        else:
            end = start
    except ValueError:
        return None
    return start, max(end, start)


def evidence_for(entry, sessions):
    """Files saved and commits made during a time entry (with a little slack either side)."""
    win = entry_window(entry)
    if not win:
        return {"files": [], "commits": []}
    lo, hi = win[0] - timedelta(minutes=TOLERANCE_MINUTES), win[1] + timedelta(minutes=TOLERANCE_MINUTES)
    files, commits = {}, []
    for s in sessions:
        for f in s["files"]:
            if lo <= datetime.fromisoformat(f["t"]) <= hi:
                prev = files.get(f["path"])
                files[f["path"]] = {**f, "new": f.get("new") or bool(prev and prev.get("new")),
                                    "opened": f.get("opened") and (not prev or prev.get("opened"))}
        commits += [c for c in s["commits"] if lo <= datetime.fromisoformat(c["t"]) <= hi]
    out = []
    for f in sorted(files.values(), key=lambda f: f["t"]):
        out.append({k: v for k, v in f.items() if v or k in ("path", "t")})
    return {"files": out, "commits": commits}


def covered(session, entries):
    s_lo, s_hi = datetime.fromisoformat(session["start"]), datetime.fromisoformat(session["end"])
    for e in entries:
        if e["auto"] or e.get("kind") != "work":
            continue
        if e.get("source") == "email" and not (e.get("history") or "").strip():
            continue  # a 15-minute email guess doesn't account for a session of document work
        win = entry_window(e)
        if win is None:
            if e["date"] == session["date"]:
                return True  # an entry without times on that day may well be this work
            continue
        if win[0] - timedelta(minutes=TOLERANCE_MINUTES) <= s_hi and s_lo <= win[1] + timedelta(minutes=TOLERANCE_MINUTES):
            return True
    return False


def unlogged(store, proj, now=None):
    """Recent work sessions with no time entry, that haven't been dismissed."""
    now = now or datetime.now()
    entries = store.items(proj, "timeline")
    gone = dismissed(proj)
    since = (now - timedelta(days=14)).isoformat()
    return [s for s in load_sessions(proj)
            if s["end"] >= since and datetime.fromisoformat(s["end"]) <= now - timedelta(minutes=PROMPT_AFTER_MINUTES)
            and s["id"] not in gone and not covered(s, entries)]


# --------------------------------------------------------------------------- background thread

def watched_folders(store):
    """Folders to watch live: the project folders, and the code folders linked into projects."""
    folders = list(store.roots)
    for p in store.projects():
        for link in linked_repos(p["path"]):
            folders.append(os.path.realpath(os.path.join(p["path"], link)))
    return folders


GAP_SECONDS = 600  # this long without the watcher running (asleep, off): fill in from Dropbox's history


def start_background(get_store, state_path, interval=60, fill_in=None):
    """In a daemon thread: record saves as they happen (livewatch) every `interval` seconds, scan the projects
    that are due (see Watcher.scan_all), and ask `fill_in(store, since, until)` to fill gaps (asleep, off,
    another computer) from Dropbox's version history: after a gap, and for each finished day."""
    from . import livewatch
    watcher = Watcher(state_path)
    live = livewatch.LiveWatch()

    def loop():
        n = 0
        while True:
            try:
                store = get_store()
                if store and store.roots:
                    if n % 5 == 0:
                        live.update(watched_folders(store))
                    paths = livewatch.drain()
                    if paths:
                        watcher.record_changes(store, paths)
                    watcher.scan_all(store)
                    _fill_gaps(watcher, store, fill_in)
                else:
                    livewatch.drain()  # second computer, or no folders: don't keep a backlog
            except Exception:  # never let a bad file stop the watcher
                pass
            n += 1
            time.sleep(interval)

    t = threading.Thread(target=loop, name="activity-watcher", daemon=True)
    t.start()
    return t


def _fill_gaps(watcher, store, fill_in, now=None):
    now = now or time.time()
    meta = watcher.state.setdefault("_meta", {})
    last = meta.get("heartbeat")
    meta["heartbeat"] = now
    if not fill_in:
        return
    todo = []
    if last and now - last > GAP_SECONDS:  # asleep or off since `last`
        todo.append((datetime.fromtimestamp(last - 300), datetime.fromtimestamp(now)))
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    if meta.get("filled_day") != yesterday:  # a finished day: saves on other computers too
        d = date.fromisoformat(yesterday)
        todo.append((datetime.combine(d, datetime.min.time()), datetime.combine(d + timedelta(days=1), datetime.min.time())))
        meta["filled_day"] = yesterday
    watcher.save()
    for since, until in todo:
        threading.Thread(target=fill_in, args=(store, since, until), name="fill-in", daemon=True).start()
