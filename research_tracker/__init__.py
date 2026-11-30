import os
import secrets

from flask import Flask, abort, g, redirect, request, session, url_for

from . import settings as settings_mod
from .store import Store


def create_app(test_config=None):
    app = Flask(__name__)
    app.jinja_env.add_extension("jinja2.ext.do")
    app.config.from_mapping(
        # The app only runs on your own computer, so a fresh key each start is fine.
        SECRET_KEY=secrets.token_hex(32),
        SETTINGS_PATH=os.environ.get("RESEARCH_TRACKER_SETTINGS", settings_mod.DEFAULT_PATH),
        MAX_CONTENT_LENGTH=20 * 1024 * 1024,  # RIS uploads
    )
    if test_config:
        app.config.update(test_config)

    @app.before_request
    def guard():
        # Only answer to this computer: blocks other machines and DNS-rebinding tricks.
        host = (request.host or "").rsplit(":", 1)[0].strip("[]")
        if host not in ("127.0.0.1", "localhost", "::1"):
            abort(403)
        # Stop other websites from submitting forms to this app.
        if request.method == "POST":
            token = session.get("csrf_token")
            if not token or request.form.get("csrf_token") != token:
                abort(400, "Your session expired (the app was probably restarted). Go back, reload the page and try again.")
        g.settings = settings_mod.load(app.config["SETTINGS_PATH"])
        g.store = Store(g.settings["roots"], g.settings["name"])
        if (not g.settings["roots"] or not g.settings["name"]) and request.endpoint not in ("views.settings", "static", "loaded_version"):
            return redirect(url_for("views.settings"))

    @app.context_processor
    def inject_csrf():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return {"csrf_token": session["csrf_token"]}

    # Which version of the code this running copy loaded (so a newer copy can replace an older one).
    try:
        import updater
        app.config["LOADED_VERSION"] = updater.local_head(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) or ""
    except ImportError:
        app.config["LOADED_VERSION"] = ""

    @app.route("/_version")
    def loaded_version():
        return {"version": app.config["LOADED_VERSION"]}

    @app.template_filter("short")
    def short(text, n=90):
        text = (text or "").strip().replace("\n", " ")
        return text if len(text) <= n else text[: n - 1].rstrip() + "…"

    @app.errorhandler(PermissionError)
    def read_only(_exc):
        return ("Dropbox wouldn't let Research Tracker save this change. You probably have view-only "
                "access to this project's folder.", 403)

    from . import views
    app.register_blueprint(views.bp)
    return app
