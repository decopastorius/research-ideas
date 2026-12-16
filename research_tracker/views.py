import os
import re
from datetime import date, datetime, timedelta

from flask import (
    Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for,
)

from . import activity as file_activity
from . import (dropboxapi, google, inbox, maildrop, mailimport, outlook, outlookflow, outlookfolders, outlookmail, overlap,
               reconstruct, ris, template, timecal)
from . import timer as running
from . import settings as settings_mod
from . import sred
from .entities import (ENTITIES, MILESTONE_VALUES, NON_SRED, PROJECT_STATUSES, SECTION_ORDER, SECTION_SRED_LINES,
                       SRED_ACTIVITIES, SRED_LINES, STATUS_FIELDS)

ALL_ACTIVITIES = SRED_ACTIVITIES + [NON_SRED]  # choices for a time entry
from .store import PROJECT_BODY, PROJECT_FIELDS

bp = Blueprint("views", __name__)

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLOSED_OPPORTUNITY = {"submitted", "accepted", "rejected", "skipped"}
REF_ENTITIES = ("hypotheses", "collaborators", "datasets")


def today():
    return date.today().isoformat()


def back_or(default):
    """Follow a form's `back` field only if it is a local path."""
    back = request.form.get("back", "")
    return back if back.startswith("/") and not back.startswith("//") else default


def get_project(key, write=False):
    proj = g.store.project(key)
    if proj is None:
        abort(404)
    if write and not proj["writable"]:
        abort(403, "This project folder is read-only for you (view-only access in Dropbox).")
    return proj


def tags_of(project):
    return [t.strip().lower() for t in (project["tags"] or "").split(",") if t.strip()]


# --------------------------------------------------------------------------- phone-readable files

OVERVIEW = "_Overview.md"
DASHBOARD = "_Dashboard.md"


def write_if_changed(folder, name, text):
    """Write a generated file, skipping unchanged content and removing Dropbox
    conflicted copies of it (it is regenerated, so they hold nothing of value)."""
    path = os.path.join(folder, name)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    try:
        stem = os.path.splitext(name)[0]
        for other in os.listdir(folder):
            if other.startswith(stem + " (") and "conflict" in other.lower():
                os.remove(os.path.join(folder, other))
        try:
            with open(path, encoding="utf-8") as f:
                if f.read() == text:
                    return
        except OSError:
            pass
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except OSError:
        pass  # read-only shared folder: nothing to do


def project_digest(proj):
    store = g.store
    data = {k: store.items(proj, k) for k in SECTION_ORDER}
    deadlines = []
    for o in data["opportunities"]:
        if o["deadline"] and o["status"] not in CLOSED_OPPORTUNITY:
            deadlines.append((o["deadline"], f"{o['name']} ({o['kind']})"))
    for d in data["datasets"]:
        if d["access_status"] not in ("expired", "declined"):
            if d["access_expires"]:
                deadlines.append((d["access_expires"], f"{d['name']}: data access expires"))
            if d["ethics_expires"]:
                deadlines.append((d["ethics_expires"], f"{d['name']}: ethics approval expires"))
    deadlines.sort()
    return data, deadlines


def refresh_overview(proj):
    if not proj or not proj["writable"]:
        return
    data, deadlines = project_digest(proj)
    text = render_template("overview.md", project=proj, data=data, refs=ref_lookup(proj),
                           deadlines=deadlines, timeline=g.store.items(proj, "timeline")[:15])
    write_if_changed(proj["path"], OVERVIEW, text)
    inbox.ensure_inbox(proj["path"])


@bp.after_app_request
def refresh_after_change(response):
    key = (request.view_args or {}).get("key")
    if request.method == "POST" and key and response.status_code < 400 and getattr(g, "store", None):
        refresh_overview(g.store.project(key))
        if ("/log" in request.path or "/timeline/" in request.path) and g.settings.get("main_computer", True):
            try:
                timecal.write_feed(g.store)  # keep the Outlook calendar of your time current
                outlookflow.sync(g.store)
            except OSError:
                pass
            try:
                overlap.reconcile(g.store, g.store.project(key))  # a new or changed entry may cover email entries
            except OSError:
                pass
            outlook.sync_soon(g.store, g.settings.get("outlook_calendar"))
            google.sync_soon(g.store, g.settings.get("google_url"), g.settings.get("google_key"))
    return response


# --------------------------------------------------------------------------- email import

def import_email(proj, announce=False):
    """Read any Outlook exports waiting in the project's Correspondence folder."""
    if not proj or not proj["writable"] or not mailimport.pending_exports(proj):
        return None
    try:
        result = mailimport.import_project(g.store, proj, delete=g.settings.get("delete_imported_email", True))
    except ImportError:
        return None  # .msg support not installed yet
    if result["emails"] or announce:
        flash(f"{proj['title']}: imported {result['emails']} new email(s) into {result['threads']} conversation(s)"
              + (" and removed the export files." if result["files"] and g.settings.get("delete_imported_email", True) else "."))
    if result.get("waiting") and announce:
        flash(f"{proj['title']}: {result['waiting']} export(s) were changed in the last 2 minutes; they'll be read once finished.")
    for err in result["errors"]:
        flash(f"{proj['title']}: couldn't read {err}. If Dropbox is still syncing it, it'll be tried again later.")
    return result


@bp.route("/p/<key>/import-email", methods=("POST",))
def import_email_now(key):
    proj = get_project(key, write=True)
    if import_email(proj, announce=True) is None:
        flash(f"No email exports waiting in {mailimport.FOLDER}.")
    return redirect(url_for("views.project", key=key) + "#discussions")


def python_identity():
    """The program macOS needs to be given access to (Full Disk Access), for the help message."""
    import sys
    app = os.path.join(sys.base_prefix, "Resources", "Python.app")
    return app if os.path.isdir(app) else os.path.realpath(sys.executable)


# --------------------------------------------------------------------------- timer (shared with the phone)

@bp.app_context_processor
def inject_timer():
    store = getattr(g, "store", None)
    state = running.load(store) if store and store.roots else None
    if not state:
        return {"running_timer": None}
    mins = running.elapsed_minutes(state)
    return {"running_timer": state, "timer_elapsed": f"{mins // 60}h {mins % 60:02d}m"}


def activity_label(a):
    return "Not SR&ED" if a == NON_SRED else a


@bp.route("/timer", methods=("GET", "POST"))
def timer_page():
    state = running.load(g.store)
    if request.method == "POST":
        action = request.form.get("action", "save")
        act = request.form.get("activity", "")
        act = act if act in ALL_ACTIVITIES else ""
        note = request.form.get("note", "").strip()
        if action == "start":
            proj = get_project(request.form.get("project", ""), write=True)
            try:
                running.start(g.store, proj, act, note)
            except ValueError as e:
                flash(str(e))
            return redirect(url_for("views.timer_page"))
        if not state:
            flash("No timer is running.")
            return redirect(url_for("views.dashboard"))
        running.change(g.store, activity=act, note=note)
        if action == "stop":
            done = running.stop(g.store)
            if done:
                proj, entry_id = done
                flash(f"Logged in {proj['title']}.")
                return redirect(url_for("views.edit_log", key=proj["key"], iid=entry_id))
        return redirect(request.form.get("back") if (request.form.get("back") or "").startswith("/") else url_for("views.timer_page"))
    projects = sorted((p for p in g.store.projects() if p["writable"]), key=lambda p: p["title"].lower())
    return render_template("timer.html", state=state, projects=projects, activities=ALL_ACTIVITIES,
                           label=activity_label, stopping=request.args.get("stop") == "1",
                           last=request.args.get("project", ""))


@bp.route("/timer/stop", methods=("POST",))
def timer_stop():
    done = running.stop(g.store)  # no activity chosen: Research Tracker suggests one from the work recorded
    if done:
        proj, entry_id = done
        flash(f"Logged in {proj['title']}.")
        return redirect(url_for("views.edit_log", key=proj["key"], iid=entry_id))
    return redirect(url_for("views.dashboard"))


@bp.route("/timer.json")
def timer_json():
    """The running timer, for the timer bar to keep itself current."""
    state = running.load(g.store) if g.store.roots else None
    return {"timer": state}


# --------------------------------------------------------------------------- updates

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def restart_soon():
    """Install anything a new version needs, then hand over to a fresh copy of the app."""
    import time
    time.sleep(1)
    import run  # the launcher, next to this package
    try:
        run.ensure_venv()
    except Exception:
        pass
    run.restart_background()


@bp.route("/update", methods=("POST",))
def update_now():
    try:
        import updater
    except ImportError:
        flash("Updating isn't available in this copy.")
        return redirect(url_for("views.settings"))
    result = updater.update(APP_DIR, force=True)
    if result["error"]:
        flash(f"Couldn't check for updates: {result['error']}")
    elif not result["updated"]:
        flash(f"You're up to date (version {result['version']}).")
    else:
        import threading
        threading.Thread(target=restart_soon, daemon=True).start()
        return render_template("updating.html", version=result["version"])
    return redirect(url_for("views.settings"))


# --------------------------------------------------------------------------- time entries to Outlook

@bp.route("/outlook/time.ics", methods=("POST",))
def outlook_batch():
    """Download time entries not yet sent to Outlook, and remember them as sent."""
    text, items = timecal.new_batch(g.store)
    if not items:
        flash("All your time entries have already been exported.")
        return redirect(url_for("views.dashboard"))
    timecal.mark_exported(g.store, items)
    return download(text, f"Research Tracker time {today()}.ics", "text/calendar")


@bp.route("/outlook/sync", methods=("POST",))
def outlook_sync():
    """Log filed emails and write time entries into the Outlook calendar now, and say how it went."""
    cal = g.settings.get("outlook_calendar", "")
    mail = g.settings.get("outlook_mail_folder", "")
    if not cal and not mail:
        flash("Choose the Outlook calendar and/or mail folder in Settings first.")
        return redirect(url_for("views.settings") + "#outlook")
    try:
        running_now = outlook.outlook_running()
    except Exception:
        running_now = False
    if not running_now:
        flash("Open Outlook first, then sync again.")
        return redirect(url_for("views.dashboard") + "#outlook")
    if mail:
        m = outlookmail.scan(g.store, mail)
        if m and m["error"]:
            flash(m["error"])
        elif m:
            flash(f'Filed emails: {m["entries"]} new time entr{"y" if m["entries"] == 1 else "ies"} '
                  f'({m["emails"]} email{"" if m["emails"] == 1 else "s"}).' if m["emails"] else
                  f'No new emails in the "{mail}" folders.')
    if not cal:
        return redirect(url_for("views.dashboard") + "#outlook")
    r = outlook.sync(g.store, cal)
    if r and r["error"]:
        flash(r["error"])
    elif r:
        n = r["created"] + r["updated"] + r["deleted"]
        flash(f'Outlook calendar "{cal}" is up to date' + (
            f" ({r['created']} added, {r['updated']} updated, {r['deleted']} removed)." if n else "."))
    return redirect(url_for("views.dashboard") + "#outlook")


# --------------------------------------------------------------------------- Power Automate (New Outlook)

FLOW_CONTENT = """subject: @{triggerOutputs()?['body/subject']}
from: @{triggerOutputs()?['body/from']}
to: @{triggerOutputs()?['body/toRecipients']}
cc: @{triggerOutputs()?['body/ccRecipients']}
received: @{triggerOutputs()?['body/receivedDateTime']}
message-id: @{triggerOutputs()?['body/internetMessageId']}
moved: @{utcNow()}"""


def dropbox_path(local):
    return dropboxapi.dropbox_path(local)


@bp.route("/automate")
def automate():
    projects = sorted((p for p in g.store.projects() if p["status"] in outlookmail.ACTIVE), key=lambda p: p["title"].lower())
    key = request.args.get("project") or (projects[0]["key"] if projects else "")
    proj = g.store.project(key) if key else None
    folder = os.path.join(proj["path"], maildrop.FOLDER) if proj else ""
    flow_file = os.path.join(g.store.roots[0], outlookflow.FILE)
    receipts = os.path.join(g.store.roots[0], outlookflow.RECEIPTS)
    return render_template("automate.html", projects=projects, project=proj, folder=folder,
                           flow_file=dropbox_path(flow_file) or flow_file,
                           shared_folder=dropbox_path(os.path.join(g.store.roots[0], outlookfolders.FOLDER))
                           or os.path.join(g.store.roots[0], outlookfolders.FOLDER),
                           receipts=dropbox_path(receipts) or receipts,
                           dropbox=dropbox_path(folder) if folder else "", content=FLOW_CONTENT,
                           file_name="@{utcNow('yyyyMMdd-HHmmss-fff')}.txt",
                           extra=g.settings.get("maildrop_folder", ""))


@bp.route("/p/<key>/emails/redo", methods=("POST",))
def redo_email_entries(key):
    proj = get_project(key, write=True)
    removed, kept = maildrop.redo_entries(g.store, proj)
    flash(f"Removed {removed} email time entr{'y' if removed == 1 else 'ies'}"
          + (f" (kept {kept} you had edited)" if kept else "")
          + ". The flow's next run (within 15 minutes) recreates them with the new topics.")
    return redirect(url_for("views.automate", project=key))


@bp.route("/dropbox/connect", methods=("GET", "POST"))
def dropbox_connect():
    """Give the Mac app its own Dropbox access (to read file version history): paste the code Dropbox shows."""
    back = request.values.get("back") or url_for("views.settings")
    if request.method == "POST":
        verifier = session_get("dropbox_verifier")
        if not verifier:
            flash("That sign-in expired: start again.")
            return redirect(url_for("views.dropbox_connect", back=back))
        try:
            dropboxapi.finish_sign_in(request.form.get("code", ""), verifier)
        except (dropboxapi.DropboxError, KeyError) as e:
            flash(f"Couldn't connect to Dropbox: {e}")
            return redirect(url_for("views.dropbox_connect", back=back))
        flash("The Mac app is connected to Dropbox.")
        return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("views.settings"))
    link, verifier = dropboxapi.start_sign_in()
    session_set("dropbox_verifier", verifier)
    return render_template("dropbox_connect.html", link=link, back=back, connected=dropboxapi.connected())


@bp.route("/dropbox/disconnect", methods=("POST",))
def dropbox_disconnect():
    dropboxapi.disconnect()
    flash("The Mac app's Dropbox access was removed (you can also remove it at dropbox.com › Settings › Connected apps).")
    return redirect(url_for("views.settings"))


def session_get(name):
    from flask import session
    return session.get(name)


def session_set(name, value):
    from flask import session
    session[name] = value


def start_reconstruct(path):
    """Reconstruct a newly adopted project's earlier work in the background (default period)."""
    proj = next((p for p in g.store.projects() if p["path"] == path), None)
    if not proj or not g.settings.get("main_computer", True):
        return
    since, until = reconstruct.default_period(proj)
    box = dropbox_path(proj["path"])
    reconstruct.run_in_background(g.store, proj, since, until,
                                  dropboxapi.Client if (box and dropboxapi.connected()) else None, box)


@bp.route("/outlook-folders/link", methods=("POST",))
def link_outlook_folder():
    """Link an Outlook folder under 1 Projects to a project (or mark it as not a project)."""
    name = request.form.get("folder", "").strip()
    key = request.form.get("project", "")
    if not name:
        abort(400)
    back = request.form.get("back", "")
    if not key:
        flash(f"Choose the project for \u201c{name}\u201d first.")
        return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("views.dashboard") + "#outlook-folders")
    if key == "_ignore":
        outlookfolders.ignore(name)
        flash(f"\u201c{name}\u201d won't be treated as a project folder.")
    else:
        proj = get_project(key, write=True)
        outlookfolders.unignore(name)
        for other in g.store.projects():  # a folder belongs to one project
            if other["key"] != key and other["meta"].get("outlook_folder", "") == name and other["writable"]:
                g.store.update_project(other, outlook_folder="")
        g.store.update_project(proj, outlook_folder=name)
        r = outlookfolders.scan(g.store)
        known = name in {f["name"] for f in outlookfolders.overview(g.store) if f["seen"]}
        flash(f"Linked \u201c{name}\u201d to {proj['title']}: {r['entries']} time entr{'y' if r['entries'] == 1 else 'ies'} from "
              f"{r['emails']} email{'' if r['emails'] == 1 else 's'} so far." if known else
              f"Linked \u201c{name}\u201d to {proj['title']}. The email flow hasn't sent that folder yet: check the name matches "
              "Outlook exactly; its emails arrive with the next nightly run.")
    back = request.form.get("back", "")
    return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("views.dashboard") + "#outlook-folders")


@bp.route("/projects/check")
def projects_check():
    """Every project next to its Dropbox folder and Outlook folder, with likely duplicates and loose folders."""
    from . import merge as merge_mod
    projects = sorted(g.store.projects(), key=lambda p: p["title"].lower())
    folders = outlookfolders.overview(g.store)
    outlook_of = {}
    for f in folders:
        if f["project"]:
            outlook_of.setdefault(f["project"]["key"], []).append(f["name"])
    rows = []
    for p in projects:
        work = [t for t in g.store.items(p, "timeline") if not t["auto"] and t.get("kind") == "work"]
        named = p["meta"].get("outlook_folder", "")
        rows.append({"project": p, "folder": os.path.relpath(p["path"], os.path.dirname(os.path.dirname(p["path"]))),
                     "outlook": outlook_of.get(p["key"]) or ([named] if named else []), "entries": len(work),
                     "hours": round(sum(t["hours"] or 0 for t in work), 1)})
    for r in rows:
        last = reconstruct.load_state(r["project"]).get("last") or {}
        r["reconstructed"] = "running" if reconstruct.running(r["project"]) else (
            "error" if last.get("error") else (last.get("at", "")[:10] if last else ""))
    return render_template("projects_check.html", rows=rows, duplicates=merge_mod.likely_duplicates(projects),
                           queue=reconstruct.queue_status(),
                           loose=g.store.candidate_folders(),
                           unlinked=[f for f in folders if not f["project"] and f["how"] != "not a project"],
                           outlook_names=[f["name"] for f in folders if f["how"] != "not a project"])


@bp.route("/coverage")
def coverage_page():
    """Where a year's hours came from, and what may be missing."""
    from . import coverage
    year = request.args.get("year") or str(date.today().year)
    if not year.isdigit():
        abort(404)
    data = coverage.report(g.store, int(year), outlookfolders.overview(g.store))
    return render_template("coverage.html", c=data, dropbox_on=dropboxapi.connected(),
                           email_files=os.path.isdir(os.path.join(g.store.roots[0], outlookfolders.FOLDER)))


@bp.route("/sred/summary", methods=("GET", "POST"))
def sred_summary():
    """A summary of one tax year's SR&ED work across the projects you'll claim (Word and PDF)."""
    from . import cra_report
    projects = sorted((p for p in g.store.projects()), key=lambda p: p["title"].lower())
    years = sorted({t["date"][:4] for p in projects for t in g.store.items(p, "timeline")
                    if not t["auto"] and t.get("kind") == "work" and t["date"][:4].isdigit()} | {str(date.today().year)},
                   reverse=True)
    if request.method == "POST":
        year = request.form.get("year", "")
        chosen = [p for p in projects if p["key"] in set(request.form.getlist("projects"))]
        if not year.isdigit() or not chosen:
            flash("Choose the year and at least one project.")
            return redirect(url_for("views.sred_summary"))
        path = cra_report.write(g.store, chosen, int(year), g.settings.get("name", ""))
        flash(f"Saved in {os.path.relpath(path, os.path.dirname(g.store.roots[0]))} (Word and PDF).")
        return send_file(path, as_attachment=True)
    default_year = years[1] if len(years) > 1 and date.today().month <= 6 else years[0]
    return render_template("sred_summary.html", projects=projects, years=years, default_year=default_year)


@bp.route("/projects/reconstruct-all", methods=("POST",))
def reconstruct_all():
    """Reconstruct the earlier work of every current project, one after another, in the background."""
    projects = [p for p in g.store.projects() if p["writable"] and p["status"] in outlookmail.ACTIVE]
    make_client = dropboxapi.Client if dropboxapi.connected() else None
    n = reconstruct.run_all_in_background(g.store, projects, make_client, dropbox_path,
                                          rebuild=bool(request.form.get("rebuild")))
    if n:
        flash(f"Reconstructing {n} project{'s' if n != 1 else ''} in the background, one after another"
              + ("" if make_client else " (code commits only: connect the Mac app to Dropbox for file history)")
              + ". Reload this page to follow it.")
    elif reconstruct.queue_status()["running"]:
        flash("It's already running.")
    else:
        flash("Every current project has been reconstructed already (tick Rebuild to redo them).")
    return redirect(url_for("views.projects_check"))


@bp.route("/projects/merge", methods=("GET", "POST"))
def merge_projects():
    """Merge one project into another (confirm first)."""
    from . import merge as merge_mod
    if not request.values.get("keep") or not request.values.get("other"):
        flash("Choose the project to merge into.")
        return redirect(url_for("views.projects_check"))
    keep = get_project(request.values.get("keep", ""), write=True)
    other = get_project(request.values.get("other", ""), write=True)
    if keep["key"] == other["key"]:
        flash("Choose two different projects.")
        return redirect(url_for("views.projects_check"))
    if request.method == "POST":
        try:
            r = merge_mod.merge(g.store, keep, other, move_files=bool(request.form.get("move_files")))
        except (OSError, ValueError) as e:
            flash(f"Couldn't merge: {e}")
            return redirect(url_for("views.projects_check"))
        flash(f"Merged \u201c{other['title']}\u201d into \u201c{keep['title']}\u201d: {r['items']} records moved; "
              f"its own files are in {r['folder']}.")
        return redirect(url_for("views.project", key=keep["key"]))
    def counts(p):
        return {"entries": sum(1 for t in g.store.items(p, "timeline") if not t["auto"] and t.get("kind") == "work"),
                "records": sum(len(g.store.items(p, k)) for k in ENTITIES), "files": len(merge_mod.own_files(p)),
                "outlook": p["meta"].get("outlook_folder", "")}
    return render_template("merge.html", keep=keep, other=other, k=counts(keep), o=counts(other),
                           projects=sorted(g.store.projects(), key=lambda p: p["title"].lower()))


@bp.route("/outlook-folders")
def outlook_folders_page():
    """Every Outlook project folder the flow has sent, and the project each belongs to."""
    projects = sorted((p for p in g.store.projects() if p["writable"]), key=lambda p: p["title"].lower())
    return render_template("outlook_folders.html", folders=outlookfolders.overview(g.store), projects=projects)


@bp.route("/p/<key>/reconstruct", methods=("GET", "POST"))
def reconstruct_page(key):
    proj = get_project(key, write=True)
    since, until = reconstruct.default_period(proj)
    if request.method == "POST":
        try:
            since = date.fromisoformat(request.form.get("since") or since.isoformat())
            until = date.fromisoformat(request.form.get("until") or until.isoformat())
        except ValueError:
            flash("Enter the dates as YYYY-MM-DD.")
            return redirect(url_for("views.reconstruct_page", key=key))
        if until <= since:
            flash("The end date must be after the start date.")
            return redirect(url_for("views.reconstruct_page", key=key))
        box = dropbox_path(proj["path"])
        make_client = dropboxapi.Client if (box and dropboxapi.connected()) else None
        if reconstruct.run_in_background(g.store, proj, since, until, make_client, box):
            flash("Reconstructing: this can take a few minutes. Reload this page to see when it's done.")
        else:
            flash("It's already running for this project.")
        return redirect(url_for("views.reconstruct_page", key=key))
    return render_template("reconstruct.html", project=proj, since=since, until=until,
                           state=reconstruct.load_state(proj), running=reconstruct.running(proj),
                           connected=dropboxapi.connected(), in_dropbox=bool(dropbox_path(proj["path"])))


@bp.route("/automate/check", methods=("POST",))
def automate_check():
    emails, entries = maildrop.scan(g.store, g.settings.get("maildrop_folder"))
    flash(f"{entries} new time entr{'y' if entries == 1 else 'ies'} from {emails} email{'' if emails == 1 else 's'}."
          if emails else "No new emails from Power Automate yet (a flow's file can take a minute to sync).")
    return redirect(request.form.get("back") or url_for("views.dashboard"))


# --------------------------------------------------------------------------- Gmail and Google Calendar

def _google_key():
    """This computer's key for your Google script, made the first time it's needed."""
    path = current_app.config["SETTINGS_PATH"]
    current = settings_mod.load(path)
    if not current.get("google_key"):
        current["google_key"] = google.new_key()
        settings_mod.save(path, current)
    return current["google_key"]


@bp.route("/google/setup", methods=("GET", "POST"))
def google_setup():
    key = _google_key()
    if request.method == "POST":
        url = request.form.get("google_url", "").strip()
        path = current_app.config["SETTINGS_PATH"]
        current = settings_mod.load(path)
        if url and not url.startswith("https://script.google.com/"):
            flash("That isn't a Google Apps Script web app address (it starts with https://script.google.com/).")
            return redirect(url_for("views.google_setup"))
        current["google_url"] = url
        settings_mod.save(path, current)
        if not url:
            flash("Google connection turned off.")
            return redirect(url_for("views.settings"))
        try:
            hello = google._call(url, key, "hello", timeout=60)
            state = google.load_state()
            state["address"] = hello.get("address", "")
            google.save_state(state)
            flash(f"Connected to Google ({hello.get('address', '')}). Forwarded emails and the calendar now sync "
                  "every few minutes.")
            google.sync_soon(g.store, url, key)
            return redirect(url_for("views.dashboard") + "#outlook")
        except google.GoogleError as e:
            flash(str(e))
            return redirect(url_for("views.google_setup"))
    return render_template("google_setup.html", script=google.script_text(key), url=g.settings.get("google_url", ""))


@bp.route("/google/sync", methods=("POST",))
def google_sync():
    if not g.settings.get("google_url"):
        flash("Set up the Google connection first.")
        return redirect(url_for("views.google_setup"))
    r = google.sync(g.store, g.settings["google_url"], g.settings.get("google_key"))
    if r and r["error"]:
        flash(r["error"])
    elif r:
        flash(f"Google: {r['entries']} new time entr{'y' if r['entries'] == 1 else 'ies'} from {r['emails']} forwarded "
              f"email{'' if r['emails'] == 1 else 's'}" + (f"; calendar: {r['calendar']}." if r["calendar"] else "; calendar up to date."))
    return redirect(url_for("views.dashboard") + "#outlook")


# --------------------------------------------------------------------------- settings

@bp.route("/settings", methods=("GET", "POST"))
def settings():
    path = current_app.config["SETTINGS_PATH"]
    current = settings_mod.load(path)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        roots = [os.path.expanduser(r.strip()) for r in request.form.get("roots", "").splitlines() if r.strip()]
        errors = []
        if not name:
            errors.append("Enter your name; it's recorded on the timeline entries you make.")
        if not roots:
            errors.append("Enter at least one folder for your projects.")
        for r in roots:
            if not os.path.isdir(r):
                if os.path.isdir(os.path.dirname(r.rstrip("/\\"))):
                    os.makedirs(r)
                else:
                    errors.append(f"Folder not found: {r}")
        if errors:
            for e in errors:
                flash(e)
            current = {"name": name, "roots": roots, "delete_imported_email": bool(request.form.get("delete_imported_email")),
                       "outlook_calendar": request.form.get("outlook_calendar", "").strip(),
                       "outlook_mail_folder": request.form.get("outlook_mail_folder", "").strip(),
                       "google_url": current.get("google_url", ""), "google_key": current.get("google_key", "")}
        else:
            saved = {**current, "name": name, "roots": roots,
                     "delete_imported_email": bool(request.form.get("delete_imported_email")),
                     "outlook_calendar": request.form.get("outlook_calendar", "").strip(),
                     "outlook_mail_folder": request.form.get("outlook_mail_folder", "").strip(),
                     "maildrop_folder": request.form.get("maildrop_folder", "").strip(),
                     "main_computer": bool(request.form.get("main_computer")),
                     "auto_confirm": bool(request.form.get("auto_confirm"))}
            settings_mod.save(path, saved)
            outlook.sync_soon(g.store, saved["outlook_calendar"])
            google.sync_soon(g.store, saved["google_url"], saved["google_key"])
            inbox.ensure_inbox(roots[0])
            flash("Settings saved.")
            return redirect(url_for("views.dashboard"))
    try:
        import updater  # lives next to run.py
        version = updater.version_info(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    except ImportError:
        version = None
    return render_template(
        "settings.html", current=current, suggestion=settings_mod.suggested_root(), version=version,
        dropboxes=settings_mod.find_dropbox(), first_run=not current["roots"], outlook_mac=outlook.available(),
        dropbox_connected=dropboxapi.connected(),
    )


# --------------------------------------------------------------------------- dashboard

@bp.route("/")
def dashboard():
    store = g.store
    projects = sorted(store.projects(), key=lambda p: p["updated"], reverse=True)
    all_tags = sorted({t for p in projects for t in tags_of(p)})
    tag = request.args.get("tag", "").strip().lower()
    if tag:
        projects = [p for p in projects if tag in tags_of(p)]

    horizon = (date.today() + timedelta(days=90)).isoformat()
    recent_past = (date.today() - timedelta(days=30)).isoformat()
    deadlines, actions, recent = [], [], []
    for p in projects:
        acts = store.items(p, "actions")
        hyps = store.items(p, "hypotheses")
        p["open_actions"] = sum(not a["done"] for a in acts)
        p["open_hyps"] = sum(h["status"] == "open" for h in hyps)
        p["conflicts"] = len(store.conflicts(p))
        for a in acts:
            if not a["done"]:
                actions.append({**a, "project": p})
        for o in store.items(p, "opportunities"):
            if o["deadline"] and today() <= o["deadline"] <= horizon and o["status"] not in CLOSED_OPPORTUNITY:
                deadlines.append({"date": o["deadline"], "label": o["name"], "badge": o["kind"],
                                  "project": p, "anchor": "opportunities"})
        for d in store.items(p, "datasets"):
            for fld, what in (("access_expires", "data access expires"), ("ethics_expires", "ethics approval expires")):
                if d[fld] and recent_past <= d[fld] <= horizon and d["access_status"] not in ("expired", "declined"):
                    deadlines.append({"date": d[fld], "label": f"{d['name']}: {what}", "badge": "dataset",
                                      "project": p, "anchor": "datasets"})
        for t in store.items(p, "timeline")[:15]:
            recent.append({**t, "project": p})
    deadlines.sort(key=lambda d: d["date"])
    actions.sort(key=lambda a: (not a["due_date"], a["due_date"], a["created"]))
    recent.sort(key=lambda t: t["created"], reverse=True)
    pipeline = {s: [p for p in projects if p["status"] == s] for s in PROJECT_STATUSES}
    notes = inbox.list_notes(store)
    main = g.settings.get("main_computer", True)
    if not tag:
        # Keep the phone-readable summaries current, including collaborators' changes.
        inbox.ensure_inbox(store.roots[0])
        for p in projects:
            if main:
                import_email(p)
            refresh_overview(p)
            if main and p["sred"] and p["writable"]:
                for y in sred.years_to_generate():
                    try:
                        sred.generate(store, p, y)  # only writes documents whose content changed
                    except ImportError:
                        break  # Word/PDF libraries not installed yet
                    except Exception:  # a document problem must never stop the dashboard
                        import traceback
                        traceback.print_exc()
                        flash(f"{p['title']}: the {y} SR&ED documents couldn't be updated (details in the log). "
                              "Your records are fine.")
                        break
        try:
            if main:
                timecal.write_feed(store)
        except OSError:
            pass
        try:
            template.ensure(store)
        except OSError:
            pass
        write_if_changed(store.roots[0], DASHBOARD, render_template(
            "dashboard.md", pipeline=pipeline, statuses=PROJECT_STATUSES, deadlines=deadlines,
            actions=actions, notes=notes, today=today()))
    return render_template(
        "dashboard.html", pipeline=pipeline, statuses=PROJECT_STATUSES, projects=projects,
        deadlines=deadlines, actions=actions[:25], recent=recent[:10], today=today(),
        tag=tag, all_tags=all_tags, notes=notes, candidates=len(store.candidate_folders()),
        blocked=store.blocked_roots(), python_app=python_identity(),
        new_time=len(timecal.new_batch(store)[1]), feed_path=os.path.join(store.roots[0], timecal.FEED),
        outlook_mac=outlook.available(), outlook_calendar=g.settings.get("outlook_calendar", ""),
        outlook_last=outlook.last_result() if outlook.available() else None,
        outlook_mail=g.settings.get("outlook_mail_folder", ""),
        unlinked_folders=outlookfolders.unlinked(projects=[p for p in projects if p["writable"]]), link_projects=sorted(
            (p for p in projects if p["writable"]), key=lambda p: p["title"].lower()),
        google_on=bool(g.settings.get("google_url")), google_last=google.last_result(),
        google_example=google.address_for(google.load_state(), projects[0]) if projects else "",
        outlook_mail_last=outlookmail.last_result() if outlook.available() else None,
        unlogged=[{"project": p, "session": s, "times": file_activity.suggested_times(s), "text": file_activity.describe(s)}
                  for p in projects if p["writable"] for s in file_activity.unlogged(store, p)],
        activities=ALL_ACTIVITIES,
    )


# --------------------------------------------------------------------------- projects

def project_form_values():
    title = " ".join(request.form.get("title", "").split())
    summary = request.form.get("summary", "").strip()
    status = request.form.get("status", "seed")
    tags = ", ".join(t.strip() for t in request.form.get("tags", "").split(",") if t.strip())
    if status not in PROJECT_STATUSES:
        status = "seed"
    return title, summary, status, tags


def project_extra_values():
    """SR&ED switch and narrative fields from the project form."""
    out = {name: request.form.get(name, "").strip() for name in PROJECT_BODY if name != "summary"}
    out["sred"] = bool(request.form.get("sred"))
    return out


@bp.route("/projects/new", methods=("GET", "POST"))
def new_project():
    if request.method == "POST":
        title, summary, status, tags = project_form_values()
        if not title:
            flash("Title is required.")
        else:
            key = g.store.create_project(title, summary, status, tags)
            proj = g.store.project(key)
            extra = project_extra_values()
            started = request.form.get("started", "").strip()
            if started and DATE_RE.match(started) and started != today():
                extra["started"] = started
            g.store.update_project(proj, **extra)
            proj = g.store.project(key)
            g.store.log(proj, f"Project created ({status})", "milestone")
            try:
                if template.ensure(g.store):
                    template.apply(g.store, proj, g.settings.get("name", ""))
            except OSError as e:
                flash(f"The project was created, but the project template couldn't be copied: {e}")
            consume_note()
            refresh_overview(proj)
            return redirect(url_for("views.project", key=key))
    return render_template("project_form.html", project=None, statuses=PROJECT_STATUSES, today=today(),
                           root=g.store.roots[0], extra_fields=PROJECT_FIELDS[1:])


@bp.route("/p/<key>")
def project(key):
    proj = get_project(key)
    import_email(proj)
    refresh_overview(proj)
    sections = {k: g.store.items(proj, k) for k in SECTION_ORDER}
    timeline = g.store.items(proj, "timeline")
    return render_template(
        "project.html", project=proj, can_edit=proj["writable"],
        sections=sections, entities=ENTITIES, order=SECTION_ORDER, refs=ref_lookup(proj),
        timeline=timeline[:12], statuses=PROJECT_STATUSES,
        today=today(), conflicts=g.store.conflicts(proj), activities=ALL_ACTIVITIES,
        sred_panel=sred_panel(proj, sections, timeline) if proj["sred"] else None,
        template_missing=template.missing(g.store, proj) if proj["writable"] else [],
        forward_to=google.address_for(google.load_state(), proj) if g.settings.get("google_url") else "",
        broken_links=broken_links(proj),
    )


def broken_links(proj):
    """Links at the top of the project whose folder doesn't exist yet (e.g. 04_code before the repo is made)."""
    out = []
    try:
        for e in os.scandir(proj["path"]):
            if e.is_symlink() and not os.path.exists(e.path):
                out.append({"name": e.name, "target": os.readlink(e.path)})
    except OSError:
        pass
    return out


@bp.route("/p/<key>/template", methods=("POST",))
def apply_template(key):
    """Add the parts of the project template this project doesn't have (never overwrites)."""
    proj = get_project(key, write=True)
    template.ensure(g.store)
    added = template.apply(g.store, proj, g.settings.get("name", ""))
    flash(f"Added {len(added)} item{'s' if len(added) != 1 else ''} from the project template." if added
          else "This project already has everything in the project template.")
    return redirect(url_for("views.project", key=key))


def sred_panel(proj, sections, timeline):
    year = date.today().year
    counts = {k: len(v) for k, v in sections.items()}
    counts["timeline"] = len(timeline)
    work = sred.work_entries(timeline, year)
    state = sred._state(os.path.join(proj["path"], sred.folder(proj)))
    docs = sorted((v for v in state.values() if v["file"].startswith(f"{year}/")), key=lambda v: v["file"])
    lines = []
    for line, label in SRED_LINES.items():
        recs = [f"{'Timeline entries' if k == 'timeline' else ENTITIES[k].plural}: {counts[k]}"
                for k, ls in SECTION_SRED_LINES.items() if line in ls and counts.get(k)]
        lines.append({"line": line, "label": label, "records": recs, "docs": [d for d in docs if d["line"] == line]})
    sred_work = [e for e in work if e["activity"] in SRED_ACTIVITIES]
    return {"year": year, "lines": lines, "hours": round(sum(e["hours"] or 0 for e in sred_work), 2),
            "other_hours": round(sum(e["hours"] or 0 for e in work if e["activity"] == NON_SRED), 2),
            "unclassified_hours": round(sum(e["hours"] or 0 for e in work if not e["activity"]), 2),
            "folder": os.path.join(sred.folder(proj), str(year)).replace(os.sep, "/"),
            "unclassified": sum(1 for e in work if not e["activity"]),
            "index": next((d for d in docs if d["line"] == "index"), None)}


@bp.route("/p/<key>/edit", methods=("GET", "POST"))
def edit_project(key):
    proj = get_project(key, write=True)
    if request.method == "POST":
        title, summary, status, tags = project_form_values()
        if not title:
            flash("Title is required.")
        else:
            started = request.form.get("started", "").strip()
            extra = project_extra_values()
            if started and DATE_RE.match(started) and started != proj["started"]:
                extra["started"] = started
            extra["outlook_folder"] = request.form.get("outlook_folder", "").strip()
            g.store.update_project(proj, title=title, summary=summary, status=status, tags=tags, **extra)
            if status != proj["status"]:
                g.store.log(proj, f"Stage changed: {proj['status']} → {status}", "milestone")
            if "started" in extra:
                g.store.log(proj, f"Start date set to {started} (was {proj['started']})", "milestone")
            return redirect(url_for("views.project", key=key))
    from . import sred_drafts
    return render_template("project_form.html", project=proj, statuses=PROJECT_STATUSES, extra_fields=PROJECT_FIELDS[1:],
                           today=today(), drafted=[f for f in sred_drafts.FIELDS if sred_drafts.is_draft(proj, f)])


@bp.route("/p/<key>/status", methods=("POST",))
def set_status(key):
    proj = get_project(key, write=True)
    status = request.form.get("status")
    if status in PROJECT_STATUSES and status != proj["status"]:
        g.store.update_project(proj, status=status)
        g.store.log(proj, f"Stage changed: {proj['status']} → {status}", "milestone")
    return redirect(back_or(url_for("views.project", key=key)))


# --------------------------------------------------------------------------- timeline

@bp.route("/p/<key>/timeline")
def timeline(key):
    proj = get_project(key)
    show_auto = request.args.get("auto", "1") == "1"
    rows = [t for t in g.store.items(proj, "timeline") if show_auto or not t["auto"]]
    months = {}
    for r in rows:
        months.setdefault(r["date"][:7] or "undated", []).append(r)
    hours = round(sum(r["hours"] or 0 for r in rows if not r["auto"]), 2)
    sred_hours = round(sum(r["hours"] or 0 for r in rows if not r["auto"] and r.get("activity") in SRED_ACTIVITIES), 2)
    unchecked = sum(1 for r in rows if not r["auto"] and (r.get("source") in ("email", "files", "reconstructed")
                    or r.get("activity_by") == "auto") and not (r.get("history") or "").strip())
    return render_template(
        "timeline.html", project=proj, can_edit=proj["writable"], months=months, unchecked=unchecked,
        show_auto=show_auto, total_hours=hours, sred_hours=sred_hours, today=today(), activities=ALL_ACTIVITIES,
    )


@bp.route("/p/<key>/log", methods=("POST",))
def log_work(key):
    proj = get_project(key, write=True)
    text = request.form.get("text", "").strip()
    when = request.form.get("date", "").strip() or today()
    kind = request.form.get("kind", "work")
    if kind not in ("work", "milestone", "note"):
        kind = "work"
    try:
        hours = float(request.form.get("hours", "").strip() or "nan")
        hours = None if hours != hours or hours < 0 else hours
    except ValueError:
        hours = None
    activity = request.form.get("activity", "")
    activity = activity if activity in ALL_ACTIVITIES else ""
    start, end = request.form.get("start", "").strip(), request.form.get("end", "").strip()
    span = minutes_between(start, end)
    if span is not None and hours is None:
        hours = round(span / 60, 2)
    if not text:
        flash("Describe the work you did.")
    elif not DATE_RE.match(when):
        flash("Date must be YYYY-MM-DD.")
    elif (start or end) and span is None:
        flash("Start and end must both be times like 09:30, with the end after the start.")
    else:
        g.store.log(proj, text, kind, auto=False, when=when, hours=hours,
                    activity=activity, start=start, end=end, source="manual")
    return redirect(back_or(url_for("views.timeline", key=key)))


def minutes_between(start, end):
    """Minutes from start to end ("HH:MM"), or None if either is missing/invalid or end isn't later."""
    try:
        h1, m1 = map(int, start.split(":"))
        h2, m2 = map(int, end.split(":"))
    except ValueError:
        return None
    a, b = h1 * 60 + m1, h2 * 60 + m2
    return b - a if 0 <= a < b <= 24 * 60 else None


# --------------------------------------------------------------------------- SR&ED documents

@bp.route("/p/<key>/sred/generate", methods=("POST",))
def sred_generate(key):
    proj = get_project(key, write=True)
    year = request.form.get("year", "")
    year = int(year) if year.isdigit() else date.today().year
    try:
        written = sred.generate(g.store, proj, year)
    except ImportError:
        flash("Word/PDF support isn't installed. Restart the app with the launcher to install it.")
        return redirect(url_for("views.project", key=key) + "#sred")
    where = os.path.join(sred.folder(proj), str(year)).replace(os.sep, "/")
    flash(f"Updated {len(written)} document{'s' if len(written) != 1 else ''} in {where}." if written
          else f"{where} documents are already up to date.")
    return redirect(url_for("views.project", key=key) + "#sred")


@bp.route("/p/<key>/sred/doc")
def sred_doc(key):
    proj = get_project(key)
    base = os.path.realpath(os.path.join(proj["path"], sred.folder(proj)))
    path = os.path.realpath(os.path.join(base, request.args.get("f", "")))
    if not path.startswith(base + os.sep) or not path.endswith((".docx", ".pdf")) or not os.path.isfile(path):
        abort(404)
    return send_file(path, as_attachment=path.endswith(".docx"))


@bp.route("/p/<key>/sred/files", methods=("GET", "POST"))
def sred_files(key):
    proj = get_project(key)
    files = sred.project_files(proj)
    if request.method == "POST":
        if not proj["writable"]:
            abort(403)
        tags = {f["path"]: [line for line in SRED_LINES if request.form.get(f"{i}-{line}")] for i, f in enumerate(files)}
        sred.save_tags(proj, tags)
        flash("Evidence lines saved.")
        return redirect(url_for("views.project", key=key) + "#sred")
    return render_template("sred_files.html", project=proj, files=files, tags=sred.load_tags(proj), lines=SRED_LINES)


@bp.route("/p/<key>/timeline/<iid>/edit", methods=("GET", "POST"))
def edit_log(key, iid):
    proj = get_project(key, write=True)
    entry = g.store.item(proj, "timeline", iid)
    if entry is None or entry["auto"]:
        abort(404)
    if request.method == "POST":
        f = request.form
        when = f.get("date", "").strip()
        activity = f.get("activity", "")
        start, end = f.get("start", "").strip(), f.get("end", "").strip()
        span = minutes_between(start, end)
        try:
            hours = float(f.get("hours", "").strip()) if f.get("hours", "").strip() else None
        except ValueError:
            hours = None
        times_changed = (start, end) != (entry["start"] or "", entry["end"] or "")
        if span is not None and times_changed and hours == entry["hours"]:
            hours = None  # new times, duration left as it was: work it out from the times
        if span is not None and hours is None:
            hours = round(span / 60, 2)
        text = f.get("text", "").strip()
        error = ("Date must be YYYY-MM-DD." if not DATE_RE.match(when) else
                 "Describe the work." if not text else
                 "Start and end must both be times like 09:30, with the end after the start." if (start or end) and span is None else None)
        if error:
            flash(error)
        else:
            chosen = activity if activity in ALL_ACTIVITIES else ""
            changed = g.store.amend_time_entry(proj, entry, {
                "date": when, "activity": chosen, "start": start, "end": end, "hours": hours, "text": text})
            if chosen and entry.get("activity_by") == "auto":
                fresh = g.store.item(proj, "timeline", iid)
                from . import learning
                learning.learn(g.store, proj, entry, chosen)  # what this correction (or confirmation) teaches
                g.store.save_item(proj, "timeline", {"activity_by": "", "activity_why": ""} if chosen != entry["activity"]
                                  else {"activity_by": ""}, existing=fresh)
            flash("Time entry corrected; the change is recorded in its history." if changed else "Nothing changed.")
            return redirect(url_for("views.timeline", key=key))
    return render_template("time_entry_form.html", project=proj, entry=entry, activities=ALL_ACTIVITIES,
                           evidence=file_activity.evidence_for(entry, file_activity.load_sessions(proj)))


@bp.route("/p/<key>/activity/<sid>/log", methods=("POST",))
def log_session(key, sid):
    proj = get_project(key, write=True)
    session = next((s for s in file_activity.load_sessions(proj) if s["id"] == sid), None)
    if session is None:
        abort(404)
    start, end = request.form.get("start", "").strip(), request.form.get("end", "").strip()
    span = minutes_between(start, end)
    if span is None:
        flash("Start and end must both be times like 09:30, with the end after the start.")
        return redirect(url_for("views.dashboard"))
    act = request.form.get("activity", "")
    g.store.log(proj, request.form.get("text", "").strip() or file_activity.describe(session), "work", auto=False,
                when=session["date"], hours=round(span / 60, 2), activity=act if act in ALL_ACTIVITIES else "",
                start=start, end=end, source="activity")
    timecal.write_feed(g.store)
    flash(f"Logged {session['date']} {start}–{end} in {proj['title']}.")
    return redirect(url_for("views.dashboard"))


@bp.route("/p/<key>/activity/<sid>/dismiss", methods=("POST",))
def dismiss_session(key, sid):
    proj = get_project(key, write=True)
    file_activity.dismiss(proj, sid)
    return redirect(url_for("views.dashboard"))


@bp.route("/learned", methods=("GET", "POST"))
def learned_page():
    """What the activity suggestions have learned from you, how often they're kept, and the auto-confirm switch."""
    from . import learning
    if request.method == "POST":
        if request.form.get("action") == "reset":
            learning.reset(g.store)
            flash("Forgotten: suggestions are back to the starting rules.")
        else:
            path = current_app.config["SETTINGS_PATH"]
            current = settings_mod.load(path)
            current["auto_confirm"] = bool(request.form.get("auto_confirm"))
            settings_mod.save(path, current)
            flash("Confident suggestions will now be confirmed for you after a day." if current["auto_confirm"]
                  else "Suggestions now wait for you to confirm them.")
        return redirect(url_for("views.learned_page"))
    return render_template("learned.html", stats=learning.stats(g.store), patterns=learning.patterns(g.store),
                           corrections=learning.corrections(g.store), describe=learning.describe,
                           auto_confirm=g.settings.get("auto_confirm", False))


@bp.route("/p/<key>/timeline/<iid>/split", methods=("POST",))
def split_entry(key, iid):
    """Accept a suggested split of a mixed entry into one entry per activity."""
    import json
    from . import classify
    proj = get_project(key, write=True)
    entry = g.store.item(proj, "timeline", iid)
    if entry is None or entry["auto"] or not entry.get("split_offer"):
        abort(404)
    plan = [tuple(p) for p in json.loads(entry["split_offer"])]
    classify.split_entry(g.store, proj, entry, plan, by_you=True)
    flash(f"Split into {len(plan)} entries, one per activity; each notes the split in its history.")
    return redirect(url_for("views.timeline", key=key))


@bp.route("/p/<key>/timeline/confirm", methods=("POST",))
def confirm_entries(key):
    """Confirm automatic entries you've checked: noted in their history, after which they're yours."""
    proj = get_project(key, write=True)
    wanted = set(request.form.getlist("ids"))
    stamp = f"{datetime.now():%Y-%m-%d %H:%M} by {g.store.user or 'unknown'}: checked and confirmed"
    n = 0
    from . import learning
    for t in g.store.items(proj, "timeline"):
        if t["id"] in wanted and not t["auto"] and not (t.get("history") or "").strip():
            if t.get("activity_by") == "auto" and t.get("activity"):
                learning.learn(g.store, proj, t, t["activity"], confirmed=True)  # a suggestion you agreed with
            g.store.save_item(proj, "timeline", {"history": stamp}, existing=t)
            n += 1
    flash(f"Confirmed {n} entr{'y' if n == 1 else 'ies'}." if n else "Tick the entries to confirm first.")
    return redirect(url_for("views.timeline", key=key))


@bp.route("/p/<key>/timeline/<iid>/delete", methods=("POST",))
def delete_log(key, iid):
    proj = get_project(key, write=True)
    item = g.store.item(proj, "timeline", iid)
    if item and not item["auto"]:
        g.store.delete_item(item)
    return redirect(url_for("views.timeline", key=key))


# --------------------------------------------------------------------------- generic sections

def get_entity(ekey):
    ent = ENTITIES.get(ekey)
    if ent is None:
        abort(404)
    return ent


def ref_lookup(proj):
    """{entity_key: {id: label}} for entities other items can point at."""
    out = {}
    for k in REF_ENTITIES:
        ent = ENTITIES[k]
        out[k] = {i["id"]: i[ent.title_field] for i in g.store.items(proj, k)}
    return out


def parse_form(ent, proj):
    values, errors = {}, []
    refs = ref_lookup(proj)
    for f in ent.fields:
        raw = request.form.get(f.name, "")
        raw = raw.strip()
        if f.type == "checkbox":
            values[f.name] = bool(raw)
            continue
        if f.type != "textarea":
            raw = " ".join(raw.split())
        if f.required and not raw:
            errors.append(f"{f.label} is required.")
        if f.type == "select" and raw not in f.choices:
            raw = f.choices[0]
        elif f.type == "date" and raw and not DATE_RE.match(raw):
            errors.append(f"{f.label} must be a date (YYYY-MM-DD).")
        elif f.type == "url" and raw and not re.match(r"^https?://", raw, re.I):
            raw = "https://" + raw
        elif f.type == "ref" and raw not in refs[f.ref]:
            raw = ""
        values[f.name] = raw
    return values, errors


def item_label(ent, item):
    text = str(item.get(ent.title_field) or "").strip().replace("\n", " ")
    return text if len(text) <= 80 else text[:79] + "…"


@bp.route("/p/<key>/<ekey>/new", methods=("GET", "POST"))
def new_item(key, ekey):
    proj = get_project(key, write=True)
    ent = get_entity(ekey)
    if request.method == "POST":
        values, errors = parse_form(ent, proj)
        if not errors:
            g.store.save_item(proj, ekey, values)
            kind = {"discussions": "discussion", "analyses": "analysis"}.get(ekey, "change")
            g.store.log(proj, f"Added {ent.singular.lower()}: {item_label(ent, values)}", kind,
                        when=values.get("date") or None)
            if consume_note():
                return redirect(url_for("views.inbox_page"))
            return redirect(url_for("views.project", key=key) + f"#{ekey}")
        for e in errors:
            flash(e)
        return render_template("item_form.html", project=proj, ent=ent, item=request.form,
                               refs=ref_lookup(proj), is_new=True)
    defaults = {"date": today()} if ekey == "discussions" else {}
    defaults.update(request.args.to_dict())  # prefill, e.g. ?hypothesis_id=...
    return render_template("item_form.html", project=proj, ent=ent, item=defaults,
                           refs=ref_lookup(proj), is_new=True)


def load_item(proj, ekey, iid):
    item = g.store.item(proj, ekey, iid)
    if item is None:
        abort(404)
    return item


@bp.route("/p/<key>/<ekey>/<iid>/edit", methods=("GET", "POST"))
def edit_item(key, ekey, iid):
    proj = get_project(key, write=True)
    ent = get_entity(ekey)
    item = load_item(proj, ekey, iid)
    if request.method == "POST":
        values, errors = parse_form(ent, proj)
        if errors:
            for e in errors:
                flash(e)
            return render_template("item_form.html", project=proj, ent=ent, item=request.form,
                                   refs=ref_lookup(proj), is_new=False, iid=iid)
        g.store.save_item(proj, ekey, values, existing=item)
        for sf in STATUS_FIELDS:
            if sf in values and values[sf] != item.get(sf):
                new = ("done" if values[sf] else "reopened") if sf == "done" else values[sf]
                kind = "milestone" if new in MILESTONE_VALUES else "change"
                g.store.log(proj, f"{ent.singular} marked {new}: {item_label(ent, values)}", kind)
        return redirect(url_for("views.project", key=key) + f"#{ekey}")
    return render_template("item_form.html", project=proj, ent=ent, item=item,
                           refs=ref_lookup(proj), is_new=False, iid=iid)


@bp.route("/p/<key>/<ekey>/<iid>/delete", methods=("POST",))
def delete_item(key, ekey, iid):
    proj = get_project(key, write=True)
    ent = get_entity(ekey)
    item = load_item(proj, ekey, iid)
    g.store.delete_item(item)
    g.store.log(proj, f"Removed {ent.singular.lower()}: {item_label(ent, item)}")
    return redirect(url_for("views.project", key=key) + f"#{ekey}")


@bp.route("/p/<key>/actions/<iid>/toggle", methods=("POST",))
def toggle_action(key, iid):
    proj = get_project(key, write=True)
    item = load_item(proj, "actions", iid)
    new = not item["done"]
    g.store.save_item(proj, "actions", {"done": new}, existing=item)
    verb = ("answered" if item["kind"] == "question" else "done") if new else "reopened"
    g.store.log(proj, f"{item['kind'].capitalize()} {verb}: {item_label(ENTITIES['actions'], item)}")
    return redirect(back_or(url_for("views.project", key=key) + "#actions"))


# --------------------------------------------------------------------------- references (EndNote)

def download(text, filename, mimetype):
    return Response(text, mimetype=mimetype,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@bp.route("/p/<key>/papers.ris")
def export_ris(key):
    proj = get_project(key)
    return download(ris.export(g.store.items(proj, "papers")), f"{proj['key']}.ris",
                    "application/x-research-info-systems")


def normalise_title(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


@bp.route("/p/<key>/papers/import", methods=("POST",))
def import_ris(key):
    proj = get_project(key, write=True)
    upload = request.files.get("file")
    if not upload or not upload.filename:
        flash("Choose a .ris or .txt file exported from EndNote.")
        return redirect(url_for("views.project", key=key) + "#papers")
    papers = ris.parse(ris.decode_bytes(upload.read()))
    existing = g.store.items(proj, "papers")
    dois = {p["doi"].lower() for p in existing if p["doi"]}
    titles = {normalise_title(p["title"]) for p in existing}
    added = skipped = 0
    for p in papers:
        if (p["doi"] and p["doi"].lower() in dois) or normalise_title(p["title"]) in titles:
            skipped += 1
            continue
        g.store.save_item(proj, "papers", {**p, "status": "to read", "relevance": "medium"})
        dois.add(p["doi"].lower())
        titles.add(normalise_title(p["title"]))
        added += 1
    if added:
        g.store.log(proj, f"Imported {added} paper{'s' if added != 1 else ''} from EndNote")
    if not papers:
        flash("No references found. In EndNote, export with the “RefMan (RIS) Export” output style.")
    else:
        flash(f"Imported {added} paper{'s' if added != 1 else ''}"
              + (f"; skipped {skipped} already in this project." if skipped else "."))
    return redirect(url_for("views.project", key=key) + "#papers")


# --------------------------------------------------------------------------- existing folders

def default_stage(root):
    """Folders under e.g. '.../Finished' probably hold completed work."""
    name = os.path.basename(os.path.normpath(root))
    return "published" if re.search(r"finish|finaliz|conclu|complet|done|archiv|encerr|old|past", name, re.I) else "active"


@bp.route("/adopt", methods=("GET", "POST"))
def adopt():
    folders = g.store.candidate_folders()
    if request.method == "POST":
        chosen = set(request.form.getlist("f"))
        added = 0
        for i, f in enumerate(folders):
            if str(i) in chosen:
                stage = request.form.get(f"stage-{g.store.roots.index(f['root'])}", default_stage(f["root"]))
                g.store.adopt_folder(f["path"], stage)
                added += 1
                start_reconstruct(f["path"])  # bring in the work done before, in the background
        flash(f"Added {added} project{'s' if added != 1 else ''}. The work done on {'them' if added != 1 else 'it'} "
              "before is being reconstructed in the background (see each project's Reconstruct earlier work page); "
              "link each one's Outlook folder on the dashboard if it isn't linked by name." if added else "No folders selected.")
        return redirect(url_for("views.dashboard") if added else url_for("views.adopt"))
    groups = [(i, r, default_stage(r), [(n, f) for n, f in enumerate(folders) if f["root"] == r])
              for i, r in enumerate(g.store.roots)]
    return render_template("adopt.html", groups=[gr for gr in groups if gr[3]], statuses=PROJECT_STATUSES)


# --------------------------------------------------------------------------- inbox

FILE_AS = [
    ("actions", "Next action / question"), ("log", "Timeline: work done"), ("discussions", "Discussion"),
    ("papers", "Paper"), ("hypotheses", "Hypothesis"), ("analyses", "Analysis"), ("datasets", "Dataset"),
    ("collaborators", "Collaborator"), ("opportunities", "Venue or grant"), ("project", "New research idea"),
]


def consume_note():
    token = request.form.get("from_inbox")
    if token and inbox.consume(g.store, token):
        flash("Note filed and removed from the inbox.")
        return True
    return False


@bp.route("/inbox")
def inbox_page():
    notes = inbox.list_notes(g.store)
    projects = sorted((p for p in g.store.projects() if p["writable"]), key=lambda p: p["title"].lower())
    return render_template("inbox.html", notes=notes, projects=projects, file_as=FILE_AS,
                           inbox_path=os.path.join(g.store.roots[0], inbox.INBOX))


@bp.route("/inbox/file", methods=("POST",))
def file_note():
    note = inbox.find(g.store, request.form.get("note"))
    if note is None:
        flash("That note is no longer in the inbox.")
        return redirect(url_for("views.inbox_page"))
    dest = request.form.get("dest", "")
    if dest == "project":
        return redirect(url_for("views.new_project", from_inbox=note["token"], **inbox.prefill(note, dest)))
    proj = g.store.project(request.form.get("project", ""))
    if proj is None:
        flash("Choose which project to file the note in.")
        return redirect(url_for("views.inbox_page"))
    if not proj["writable"]:
        abort(403, "This project folder is read-only for you (view-only access in Dropbox).")
    if dest == "log":
        text = note["title"] + (f": {note['body']}" if note["body"] else "")
        g.store.log(proj, text, "work", auto=False, when=note["date"])
        inbox.consume(g.store, note["token"])
        refresh_overview(proj)
        flash(f"Logged on the timeline of “{proj['title']}”.")
        return redirect(url_for("views.inbox_page"))
    if dest not in ENTITIES:
        abort(400)
    return redirect(url_for("views.new_item", key=proj["key"], ekey=dest, from_inbox=note["token"],
                            **inbox.prefill(note, dest)))


@bp.route("/inbox/discard", methods=("POST",))
def discard_note():
    if inbox.consume(g.store, request.form.get("note")):
        flash("Note deleted (Dropbox keeps deleted files for a while if you need it back).")
    return redirect(url_for("views.inbox_page"))


# --------------------------------------------------------------------------- export & search

@bp.route("/p/<key>/export.md")
def export_markdown(key):
    proj = get_project(key)
    data = {k: g.store.items(proj, k) for k in SECTION_ORDER}
    timeline_rows = list(reversed(g.store.items(proj, "timeline")))
    text = render_template("export.md", project=proj, data=data, entities=ENTITIES,
                           order=SECTION_ORDER, refs=ref_lookup(proj), timeline=timeline_rows)
    return download(text, f"{proj['key']}-summary.md", "text/markdown")


@bp.route("/search")
def search():
    q = request.args.get("q", "").strip()
    results = []
    if q:
        needle = q.lower()
        for p in g.store.projects():
            if needle in " ".join([p["title"], p["summary"], p["tags"]]).lower():
                results.append(("Project", p["title"], url_for("views.project", key=p["key"]), p["title"]))
            for k in SECTION_ORDER:
                ent = ENTITIES[k]
                cols = [f.name for f in ent.fields if f.type in ("text", "textarea")]
                for i in g.store.items(p, k):
                    if any(needle in str(i.get(c) or "").lower() for c in cols):
                        results.append((ent.singular, i[ent.title_field],
                                        url_for("views.project", key=p["key"]) + f"#{k}-{i['id']}",
                                        p["title"]))
    return render_template("search.html", q=q, results=results)
