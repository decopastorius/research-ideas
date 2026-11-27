import os
import re
from datetime import date, timedelta

from flask import (
    Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, url_for,
)

from . import ris
from . import settings as settings_mod
from .entities import ENTITIES, MILESTONE_VALUES, PROJECT_STATUSES, SECTION_ORDER, STATUS_FIELDS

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
            current = {"name": name, "roots": roots}
        else:
            settings_mod.save(path, {"name": name, "roots": roots})
            flash("Settings saved.")
            return redirect(url_for("views.dashboard"))
    return render_template(
        "settings.html", current=current, suggestion=settings_mod.suggested_root(),
        dropboxes=settings_mod.find_dropbox(), first_run=not current["roots"],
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
    return render_template(
        "dashboard.html", pipeline=pipeline, statuses=PROJECT_STATUSES, projects=projects,
        deadlines=deadlines, actions=actions[:25], recent=recent[:10], today=today(),
        tag=tag, all_tags=all_tags,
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


@bp.route("/projects/new", methods=("GET", "POST"))
def new_project():
    if request.method == "POST":
        title, summary, status, tags = project_form_values()
        if not title:
            flash("Title is required.")
        else:
            key = g.store.create_project(title, summary, status, tags)
            proj = g.store.project(key)
            g.store.log(proj, f"Project created ({status})", "milestone")
            return redirect(url_for("views.project", key=key))
    return render_template("project_form.html", project=None, statuses=PROJECT_STATUSES,
                           root=g.store.roots[0])


@bp.route("/p/<key>")
def project(key):
    proj = get_project(key)
    sections = {k: g.store.items(proj, k) for k in SECTION_ORDER}
    return render_template(
        "project.html", project=proj, can_edit=proj["writable"],
        sections=sections, entities=ENTITIES, order=SECTION_ORDER, refs=ref_lookup(proj),
        timeline=g.store.items(proj, "timeline")[:12], statuses=PROJECT_STATUSES,
        today=today(), conflicts=g.store.conflicts(proj),
    )


@bp.route("/p/<key>/edit", methods=("GET", "POST"))
def edit_project(key):
    proj = get_project(key, write=True)
    if request.method == "POST":
        title, summary, status, tags = project_form_values()
        if not title:
            flash("Title is required.")
        else:
            g.store.update_project(proj, title=title, summary=summary, status=status, tags=tags)
            if status != proj["status"]:
                g.store.log(proj, f"Stage changed: {proj['status']} → {status}", "milestone")
            return redirect(url_for("views.project", key=key))
    return render_template("project_form.html", project=proj, statuses=PROJECT_STATUSES)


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
    hours = sum(r["hours"] or 0 for r in rows if not r["auto"])
    return render_template(
        "timeline.html", project=proj, can_edit=proj["writable"], months=months,
        show_auto=show_auto, total_hours=hours, today=today(),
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
    if not text:
        flash("Describe the work you did.")
    elif not DATE_RE.match(when):
        flash("Date must be YYYY-MM-DD.")
    else:
        g.store.log(proj, text, kind, auto=False, when=when, hours=hours)
    return redirect(back_or(url_for("views.timeline", key=key)))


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
