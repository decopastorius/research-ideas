import sqlite3
from datetime import date

import click
from flask import current_app, g


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with current_app.open_resource("schema.sql") as f:
        get_db().executescript(f.read().decode("utf8"))


def log_event(project_id, text, kind="change", user_id=None, auto=True, when=None, hours=None):
    """Append to a project's timeline and bump its updated_at."""
    db = get_db()
    db.execute(
        "INSERT INTO timeline (project_id, user_id, date, kind, text, hours, auto)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (project_id, user_id, when or date.today().isoformat(), kind, text, hours, int(auto)),
    )
    db.execute("UPDATE projects SET updated_at = datetime('now') WHERE id = ?", (project_id,))


@click.command("init-db")
def init_db_command():
    """Create the database tables (safe to re-run)."""
    init_db()
    click.echo("Database initialised.")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
