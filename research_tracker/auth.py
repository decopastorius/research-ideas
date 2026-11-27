import functools

from flask import (
    Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.before_app_request
def load_user():
    uid = session.get("user_id")
    g.user = None
    if uid is not None:
        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(**kwargs)
    return wrapped


@bp.route("/register", methods=("GET", "POST"))
def register():
    if not current_app.config["ALLOW_REGISTRATION"]:
        flash("Registration is closed. Ask the administrator for an account.")
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        name = request.form.get("name", "").strip()
        password = request.form.get("password", "")
        error = None
        if not email or "@" not in email:
            error = "A valid email is required."
        elif not name:
            error = "Name is required."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        db = get_db()
        if error is None:
            try:
                db.execute(
                    "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
                    (email, name, generate_password_hash(password)),
                )
                db.commit()
            except db.IntegrityError:
                error = "An account with that email already exists."
            else:
                flash("Account created. Please log in.")
                return redirect(url_for("auth.login"))
        flash(error)
    return render_template("auth/register.html")


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], request.form.get("password", "")):
            flash("Incorrect email or password.")
        else:
            csrf = session.get("csrf_token")
            session.clear()
            session["user_id"] = user["id"]
            if csrf:
                session["csrf_token"] = csrf
            nxt = request.args.get("next", "")
            # Only follow local redirects.
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = url_for("views.dashboard")
            return redirect(nxt)
    return render_template("auth/login.html")


@bp.route("/logout", methods=("POST",))
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
