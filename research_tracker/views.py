import re
from datetime import date, timedelta

from flask import (
    Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for,
)

from .auth import login_required
from .db import get_db, log_event
from .entities import ENTITIES, PROJECT_STATUSES, ROLES, SECTION_ORDER

bp = Blueprint("views", __name__)

ROLE_RANK = {"viewer": 0, "editor": 1, "owner": 2}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLOSED_OPPORTUNITY = ("submitted", "accepted", "rejected", "skipped")


# --------------------------------------------------------------------------- access

def get_project(pid, need="viewer"):
    """Return (project, role) or abort. Non-members get 404 so projects can't be probed."""
    row = get_db().execute(
        "SELECT p.*, m.role FROM projects p JOIN memberships m ON m.project_id = p.id"
        " WHERE p.id = ? AND m.user_id = ?",
        (pid, g.user["id"]),
    ).fetchone()
    if row is None:
        abort(404)
    if ROLE_RANK[row["role"]] < ROLE_RANK[need]:
        abort(403)
    return row, row["role"]


def my_project_ids_sql():
    return "SELECT project_id FROM memberships WHERE user_id = ?"


def back_or(default):
    """Follow a form's `back` field only if it is a local path."""
    back = request.form.get("back", "")
    return back if back.startswith("/") and not back.startswith("//") else default


# --------------------------------------------------------------------------- dashboard

@bp.route("/")
@login_required
def dashboard():
    db = get_db()
    uid = g.user["id"]
    projects = db.execute(
        "SELECT p.*, m.role,"
        " (SELECT COUNT(*) FROM actions a WHERE a.project_id = p.id AND a.done = 0) AS open_actions,"
        " (SELECT COUNT(*) FROM hypotheses h WHERE h.project_id = p.id AND h.status = 'open') AS open_hyps"
        " FROM projects p JOIN memberships m ON m.project_id = p.id"
        " WHERE m.user_id = ? ORDER BY p.updated_at DESC",
        (uid,),
    ).fetchall()
    tag = request.args.get("tag", "").strip().lower()
    if tag:
        projects = [p for p in projects if tag in tags_of(p)]
    pipeline = {s: [p for p in projects if p["status"] == s] for s in PROJECT_STATUSES}

    today = date.today()
    horizon = (today + timedelta(days=90)).isoformat()
    deadlines = db.execute(
        "SELECT o.*, p.title AS project_title FROM opportunities o JOIN projects p ON p.id = o.project_id"
        f" WHERE o.project_id IN ({my_project_ids_sql()}) AND o.deadline != ''"
        f" AND o.deadline >= ? AND o.deadline <= ? AND o.status NOT IN {CLOSED_OPPORTUNITY}"
        " ORDER BY o.deadline",
        (uid, today.isoformat(), horizon),
    ).fetchall()
    actions = db.execute(
        "SELECT a.*, p.title AS project_title FROM actions a JOIN projects p ON p.id = a.project_id"
        f" WHERE a.project_id IN ({my_project_ids_sql()}) AND a.done = 0"
        " ORDER BY CASE WHEN a.due_date = '' THEN 1 ELSE 0 END, a.due_date, a.created_at LIMIT 25",
        (uid,),
    ).fetchall()
    recent = db.execute(
        "SELECT t.*, p.title AS project_title, u.name AS user_name FROM timeline t"
        " JOIN projects p ON p.id = t.project_id LEFT JOIN users u ON u.id = t.user_id"
        f" WHERE t.project_id IN ({my_project_ids_sql()})"
        " ORDER BY t.created_at DESC, t.id DESC LIMIT 10",
        (uid,),
    ).fetchall()
    all_tags = sorted({t for p in projects for t in tags_of(p)})
    return render_template(
        "dashboard.html", pipeline=pipeline, statuses=PROJECT_STATUSES, projects=projects,
        deadlines=deadlines, actions=actions, recent=recent, today=today.isoformat(),
        tag=tag, all_tags=all_tags,
    )


def tags_of(project):
    return [t.strip().lower() for t in (project["tags"] or "").split(",") if t.strip()]


# --------------------------------------------------------------------------- projects

def project_form_values():
    title = request.form.get("title", "").strip()
    summary = request.form.get("summary", "").strip()
    status = request.form.get("status", "seed")
    tags = ", ".join(t.strip() for t in request.form.get("tags", "").split(",") if t.strip())
    if status not in PROJECT_STATUSES:
        status = "seed"
    return title, summary, status, tags


@bp.route("/projects/new", methods=("GET", "POST"))
@login_required
def new_project():
    if request.method == "POST":
        title, summary, status, tags = project_form_values()
        if not title:
            flash("Title is required.")
        else:
            db = get_db()
            cur = db.execute(
                "INSERT INTO projects (title, summary, status, tags, created_by) VALUES (?, ?, ?, ?, ?)",
                (title, summary, status, tags, g.user["id"]),
            )
            pid = cur.lastrowid
            db.execute(
                "INSERT INTO memberships (project_id, user_id, role) VALUES (?, ?, 'owner')",
                (pid, g.user["id"]),
            )
            log_event(pid, f"Project created ({status})", "milestone", g.user["id"])
            db.commit()
            return redirect(url_for("views.project", pid=pid))
    return render_template("project_form.html", project=None, statuses=PROJECT_STATUSES)


@bp.route("/p/<int:pid>")
@login_required
def project(pid):
    proj, role = get_project(pid)
    db = get_db()
    sections = {}
    for key in SECTION_ORDER:
        ent = ENTITIES[key]
        sections[key] = db.execute(
            f"SELECT * FROM {ent.key} WHERE project_id = ? ORDER BY {ent.order_by}", (pid,)
        ).fetchall()
    refs = ref_lookup(pid)
    timeline = db.execute(
        "SELECT t.*, u.name AS user_name FROM timeline t LEFT JOIN users u ON u.id = t.user_id"
        " WHERE t.project_id = ? ORDER BY t.date DESC, t.id DESC LIMIT 12",
        (pid,),
    ).fetchall()
    return render_template(
        "project.html", project=proj, role=role, can_edit=ROLE_RANK[role] >= 1,
        sections=sections, entities=ENTITIES, order=SECTION_ORDER, refs=refs,
        timeline=timeline, statuses=PROJECT_STATUSES, today=date.today().isoformat(),
    )


@bp.route("/p/<int:pid>/edit", methods=("GET", "POST"))
@login_required
def edit_project(pid):
    proj, _ = get_project(pid, "editor")
    if request.method == "POST":
        title, summary, status, tags = project_form_values()
        if not title:
            flash("Title is required.")
        else:
            db = get_db()
            db.execute(
                "UPDATE projects SET title = ?, summary = ?, status = ?, tags = ? WHERE id = ?",
                (title, summary, status, tags, pid),
            )
            if status != proj["status"]:
                log_event(pid, f"Stage changed: {proj['status']} → {status}", "milestone", g.user["id"])
            else:
                log_event(pid, "Project details updated", "change", g.user["id"])
            db.commit()
            return redirect(url_for("views.project", pid=pid))
    return render_template("project_form.html", project=proj, statuses=PROJECT_STATUSES)


@bp.route("/p/<int:pid>/status", methods=("POST",))
@login_required
def set_status(pid):
    proj, _ = get_project(pid, "editor")
    status = request.form.get("status")
    if status in PROJECT_STATUSES and status != proj["status"]:
        db = get_db()
        db.execute("UPDATE projects SET status = ? WHERE id = ?", (status, pid))
        log_event(pid, f"Stage changed: {proj['status']} → {status}", "milestone", g.user["id"])
        db.commit()
    return redirect(back_or(url_for("views.project", pid=pid)))


@bp.route("/p/<int:pid>/delete", methods=("POST",))
@login_required
def delete_project(pid):
    proj, _ = get_project(pid, "owner")
    if request.form.get("confirm_title", "").strip() != proj["title"]:
        flash("Type the project title exactly to confirm deletion.")
        return redirect(url_for("views.edit_project", pid=pid))
    db = get_db()
    db.execute("DELETE FROM projects WHERE id = ?", (pid,))
    db.commit()
    flash(f"Deleted “{proj['title']}”.")
    return redirect(url_for("views.dashboard"))


# --------------------------------------------------------------------------- members

@bp.route("/p/<int:pid>/members", methods=("GET", "POST"))
@login_required
def members(pid):
    proj, role = get_project(pid)
    db = get_db()
    if request.method == "POST":
        if role != "owner":
            abort(403)
        op = request.form.get("op")
        if op == "add":
            email = request.form.get("email", "").strip().lower()
            new_role = request.form.get("role", "viewer")
            user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if new_role not in ROLES:
                flash("Unknown role.")
            elif user is None:
                flash(f"No account for {email}. Ask them to register first, then add them here.")
            else:
                db.execute(
                    "INSERT INTO memberships (project_id, user_id, role) VALUES (?, ?, ?)"
                    " ON CONFLICT(project_id, user_id) DO UPDATE SET role = excluded.role",
                    (pid, user["id"], new_role),
                )
                log_event(pid, f"Shared with {user['name']} as {new_role}", "change", g.user["id"])
                db.commit()
        elif op in ("role", "remove"):
            target = int(request.form.get("user_id", 0))
            owners = db.execute(
                "SELECT COUNT(*) FROM memberships WHERE project_id = ? AND role = 'owner'", (pid,)
            ).fetchone()[0]
            current = db.execute(
                "SELECT m.role, u.name FROM memberships m JOIN users u ON u.id = m.user_id"
                " WHERE m.project_id = ? AND m.user_id = ?", (pid, target),
            ).fetchone()
            new_role = request.form.get("role")
            losing_owner = current and current["role"] == "owner" and (op == "remove" or new_role != "owner")
            if current is None:
                flash("That person is not a member.")
            elif losing_owner and owners <= 1:
                flash("A project needs at least one owner.")
            elif op == "remove":
                db.execute("DELETE FROM memberships WHERE project_id = ? AND user_id = ?", (pid, target))
                log_event(pid, f"Removed {current['name']}", "change", g.user["id"])
                db.commit()
                if target == g.user["id"]:
                    return redirect(url_for("views.dashboard"))
            elif new_role in ROLES:
                db.execute(
                    "UPDATE memberships SET role = ? WHERE project_id = ? AND user_id = ?",
                    (new_role, pid, target),
                )
                db.commit()
        return redirect(url_for("views.members", pid=pid))
    people = db.execute(
        "SELECT u.id, u.name, u.email, m.role FROM memberships m JOIN users u ON u.id = m.user_id"
        " WHERE m.project_id = ? ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'editor' THEN 1 ELSE 2 END, u.name",
        (pid,),
    ).fetchall()
    return render_template("members.html", project=proj, role=role, people=people, roles=ROLES)


# --------------------------------------------------------------------------- timeline

@bp.route("/p/<int:pid>/timeline")
@login_required
def timeline(pid):
    proj, role = get_project(pid)
    show_auto = request.args.get("auto", "1") == "1"
    sql = (
        "SELECT t.*, u.name AS user_name FROM timeline t LEFT JOIN users u ON u.id = t.user_id"
        " WHERE t.project_id = ?"
    )
    if not show_auto:
        sql += " AND t.auto = 0"
    rows = get_db().execute(sql + " ORDER BY t.date DESC, t.id DESC", (pid,)).fetchall()
    months = {}
    for r in rows:
        months.setdefault(r["date"][:7], []).append(r)
    hours = sum(r["hours"] or 0 for r in rows if not r["auto"])
    return render_template(
        "timeline.html", project=proj, role=role, can_edit=ROLE_RANK[role] >= 1,
        months=months, show_auto=show_auto, total_hours=hours, today=date.today().isoformat(),
    )


@bp.route("/p/<int:pid>/log", methods=("POST",))
@login_required
def log_work(pid):
    get_project(pid, "editor")
    text = request.form.get("text", "").strip()
    when = request.form.get("date", "").strip() or date.today().isoformat()
    kind = request.form.get("kind", "work")
    if kind not in ("work", "milestone", "note"):
        kind = "work"
    hours = request.form.get("hours", "").strip()
    try:
        hours = float(hours) if hours else None
    except ValueError:
        hours = None
    if not text:
        flash("Describe the work you did.")
    elif not DATE_RE.match(when):
        flash("Date must be YYYY-MM-DD.")
    else:
        log_event(pid, text, kind, g.user["id"], auto=False, when=when, hours=hours)
        get_db().commit()
    return redirect(back_or(url_for("views.timeline", pid=pid)))


@bp.route("/p/<int:pid>/timeline/<int:eid>/delete", methods=("POST",))
@login_required
def delete_log(pid, eid):
    get_project(pid, "editor")
    db = get_db()
    db.execute("DELETE FROM timeline WHERE id = ? AND project_id = ? AND auto = 0", (eid, pid))
    db.commit()
    return redirect(url_for("views.timeline", pid=pid))


# --------------------------------------------------------------------------- generic sections

def get_entity(key):
    ent = ENTITIES.get(key)
    if ent is None:
        abort(404)
    return ent


def ref_lookup(pid):
    """{entity_key: {id: label}} for entities other rows can point at."""
    db = get_db()
    out = {}
    for key in ("hypotheses", "collaborators"):
        ent = ENTITIES[key]
        out[key] = {
            r["id"]: r[ent.title_field]
            for r in db.execute(f"SELECT id, {ent.title_field} FROM {key} WHERE project_id = ?", (pid,))
        }
    return out


def parse_form(ent, pid):
    values, errors = {}, []
    refs = ref_lookup(pid)
    for f in ent.fields:
        raw = request.form.get(f.name, "")
        raw = raw.strip() if isinstance(raw, str) else raw
        if f.type == "checkbox":
            values[f.name] = 1 if request.form.get(f.name) else 0
            continue
        if f.required and not raw:
            errors.append(f"{f.label} is required.")
        if f.type == "select" and raw not in f.choices:
            raw = f.choices[0]
        elif f.type == "date" and raw and not DATE_RE.match(raw):
            errors.append(f"{f.label} must be a date (YYYY-MM-DD).")
        elif f.type == "url" and raw and not re.match(r"^https?://", raw):
            raw = "https://" + raw
        elif f.type == "ref":
            raw = int(raw) if raw.isdigit() and int(raw) in refs[f.ref] else None
        values[f.name] = raw
    return values, errors


def item_label(ent, values):
    text = str(values[ent.title_field] or "").strip().replace("\n", " ")
    return text if len(text) <= 80 else text[:79] + "…"


STATUS_FIELDS = ("status", "outcome", "done")


@bp.route("/p/<int:pid>/<key>/new", methods=("GET", "POST"))
@login_required
def new_item(pid, key):
    proj, _ = get_project(pid, "editor")
    ent = get_entity(key)
    if request.method == "POST":
        values, errors = parse_form(ent, pid)
        if errors:
            for e in errors:
                flash(e)
        else:
            db = get_db()
            cols = list(values)
            db.execute(
                f"INSERT INTO {ent.key} (project_id, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
                [pid] + [values[c] for c in cols],
            )
            kind = {"discussions": "discussion", "experiments": "experiment"}.get(key, "change")
            when = values.get("date") or None
            log_event(pid, f"Added {ent.singular.lower()}: {item_label(ent, values)}", kind,
                      g.user["id"], when=when)
            db.commit()
            return redirect(url_for("views.project", pid=pid) + f"#{key}")
        return render_template("item_form.html", project=proj, ent=ent, item=request.form,
                               refs=ref_lookup(pid), is_new=True)
    defaults = {"date": date.today().isoformat()} if key == "discussions" else {}
    for k in request.args:  # allow prefilling, e.g. ?hypothesis_id=3
        defaults[k] = request.args[k]
    return render_template("item_form.html", project=proj, ent=ent, item=defaults,
                           refs=ref_lookup(pid), is_new=True)


def load_item(ent, pid, iid):
    row = get_db().execute(
        f"SELECT * FROM {ent.key} WHERE id = ? AND project_id = ?", (iid, pid)
    ).fetchone()
    if row is None:
        abort(404)
    return row


@bp.route("/p/<int:pid>/<key>/<int:iid>/edit", methods=("GET", "POST"))
@login_required
def edit_item(pid, key, iid):
    proj, _ = get_project(pid, "editor")
    ent = get_entity(key)
    item = load_item(ent, pid, iid)
    if request.method == "POST":
        values, errors = parse_form(ent, pid)
        if errors:
            for e in errors:
                flash(e)
            return render_template("item_form.html", project=proj, ent=ent, item=request.form,
                                   refs=ref_lookup(pid), is_new=False, iid=iid)
        db = get_db()
        cols = list(values)
        db.execute(
            f"UPDATE {ent.key} SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ? AND project_id = ?",
            [values[c] for c in cols] + [iid, pid],
        )
        for sf in STATUS_FIELDS:
            if sf in values and values[sf] != item[sf]:
                new = ("done" if values[sf] else "reopened") if sf == "done" else values[sf]
                kind = "milestone" if new in ("supported", "refuted", "supports", "refutes", "accepted") else "change"
                log_event(pid, f"{ent.singular} marked {new}: {item_label(ent, values)}", kind, g.user["id"])
        db.commit()
        return redirect(url_for("views.project", pid=pid) + f"#{key}")
    return render_template("item_form.html", project=proj, ent=ent, item=item,
                           refs=ref_lookup(pid), is_new=False, iid=iid)


@bp.route("/p/<int:pid>/<key>/<int:iid>/delete", methods=("POST",))
@login_required
def delete_item(pid, key, iid):
    get_project(pid, "editor")
    ent = get_entity(key)
    item = load_item(ent, pid, iid)
    db = get_db()
    db.execute(f"DELETE FROM {ent.key} WHERE id = ? AND project_id = ?", (iid, pid))
    log_event(pid, f"Removed {ent.singular.lower()}: {item_label(ent, item)}", "change", g.user["id"])
    db.commit()
    return redirect(url_for("views.project", pid=pid) + f"#{key}")


@bp.route("/p/<int:pid>/actions/<int:iid>/toggle", methods=("POST",))
@login_required
def toggle_action(pid, iid):
    get_project(pid, "editor")
    ent = ENTITIES["actions"]
    item = load_item(ent, pid, iid)
    db = get_db()
    new = 0 if item["done"] else 1
    db.execute("UPDATE actions SET done = ? WHERE id = ?", (new, iid))
    verb = ("answered" if item["kind"] == "question" else "done") if new else "reopened"
    log_event(pid, f"{item['kind'].capitalize()} {verb}: {item_label(ent, item)}", "change", g.user["id"])
    db.commit()
    return redirect(back_or(url_for("views.project", pid=pid) + "#actions"))


# --------------------------------------------------------------------------- exports & search

def bibtex_key(paper):
    first = re.split(r"[,\s;]+", (paper["authors"] or "anon").strip())[0] or "anon"
    word = next((w for w in re.findall(r"[A-Za-z]+", paper["title"]) if len(w) > 3), "paper")
    return re.sub(r"[^A-Za-z0-9]", "", f"{first}{paper['year']}{word}").lower() or f"paper{paper['id']}"


def bib_escape(s):
    return (s or "").replace("{", "\\{").replace("}", "\\}")


@bp.route("/p/<int:pid>/papers.bib")
@login_required
def export_bibtex(pid):
    proj, _ = get_project(pid)
    papers = get_db().execute("SELECT * FROM papers WHERE project_id = ? ORDER BY year, title", (pid,)).fetchall()
    entries, seen = [], {}
    for p in papers:
        key = bibtex_key(p)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            key += chr(ord("a") + seen[key] - 2)
        authors = " and ".join(a.strip() for a in re.split(r";|\band\b", p["authors"]) if a.strip()) \
            if ";" in p["authors"] or " and " in p["authors"] else p["authors"]
        fields = [("title", p["title"]), ("author", authors), ("year", p["year"]),
                  ("journal", p["venue"]), ("doi", p["doi"]), ("url", p["url"])]
        body = ",\n".join(f"  {k} = {{{bib_escape(v)}}}" for k, v in fields if v)
        entries.append(f"@article{{{key},\n{body}\n}}")
    slug = re.sub(r"[^a-z0-9]+", "-", proj["title"].lower()).strip("-") or "papers"
    return Response("\n\n".join(entries) + "\n", mimetype="application/x-bibtex",
                    headers={"Content-Disposition": f'attachment; filename="{slug}.bib"'})


@bp.route("/p/<int:pid>/export.md")
@login_required
def export_markdown(pid):
    proj, _ = get_project(pid)
    db = get_db()
    data = {k: db.execute(f"SELECT * FROM {k} WHERE project_id = ? ORDER BY {ENTITIES[k].order_by}", (pid,)).fetchall()
            for k in SECTION_ORDER}
    timeline_rows = db.execute(
        "SELECT * FROM timeline WHERE project_id = ? ORDER BY date, id", (pid,)).fetchall()
    text = render_template("export.md", project=proj, data=data, entities=ENTITIES,
                           order=SECTION_ORDER, refs=ref_lookup(pid), timeline=timeline_rows)
    slug = re.sub(r"[^a-z0-9]+", "-", proj["title"].lower()).strip("-") or "project"
    return Response(text, mimetype="text/markdown",
                    headers={"Content-Disposition": f'attachment; filename="{slug}.md"'})


@bp.route("/search")
@login_required
def search():
    q = request.args.get("q", "").strip()
    results = []
    if q:
        db = get_db()
        like = f"%{q}%"
        uid = g.user["id"]
        for p in db.execute(
            f"SELECT * FROM projects WHERE id IN ({my_project_ids_sql()})"
            " AND (title LIKE ? OR summary LIKE ? OR tags LIKE ?)", (uid, like, like, like)):
            results.append(("Project", p["title"], url_for("views.project", pid=p["id"]), p["title"]))
        for key in SECTION_ORDER:
            ent = ENTITIES[key]
            text_cols = [f.name for f in ent.fields if f.type in ("text", "textarea")]
            cond = " OR ".join(f"x.{c} LIKE ?" for c in text_cols)
            for r in db.execute(
                f"SELECT x.*, p.title AS project_title FROM {key} x JOIN projects p ON p.id = x.project_id"
                f" WHERE x.project_id IN ({my_project_ids_sql()}) AND ({cond}) LIMIT 50",
                [uid] + [like] * len(text_cols)):
                results.append((ent.singular, r[ent.title_field],
                                url_for("views.project", pid=r["project_id"]) + f"#{key}-{r['id']}",
                                r["project_title"]))
    return render_template("search.html", q=q, results=results)
