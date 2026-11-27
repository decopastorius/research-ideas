import os
import secrets

from flask import Flask, abort, request, session

from . import db


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("RESEARCH_TRACKER_SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.environ.get(
            "RESEARCH_TRACKER_DB", os.path.join(app.instance_path, "research.sqlite")
        ),
        # Set to "0" to stop new sign-ups once your collaborators have accounts.
        ALLOW_REGISTRATION=os.environ.get("RESEARCH_TRACKER_ALLOW_REGISTRATION", "1") == "1",
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    with app.app_context():
        db.init_db()

    # Minimal CSRF protection: every POST must echo the per-session token.
    @app.before_request
    def check_csrf():
        if request.method == "POST" and not app.config.get("TESTING_SKIP_CSRF"):
            token = session.get("csrf_token")
            if not token or request.form.get("csrf_token") != token:
                abort(400, "Invalid or missing CSRF token; reload the page and try again.")

    @app.context_processor
    def inject_csrf():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return {"csrf_token": session["csrf_token"]}

    @app.template_filter("short")
    def short(text, n=90):
        text = (text or "").strip().replace("\n", " ")
        return text if len(text) <= n else text[: n - 1].rstrip() + "…"

    from . import auth, views
    app.register_blueprint(auth.bp)
    app.register_blueprint(views.bp)
    return app
