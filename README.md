# Research Tracker

A small self-hosted web app for keeping track of research ideas. Each idea is a
**project** you can share with specific people.

Each project holds:

| Section | What it tracks |
|---|---|
| **Stage** | seed → exploring → active → writing → submitted → published / parked |
| **Hypotheses** | Falsifiable claims, marked open / supported / refuted / revised / abandoned |
| **Experiments & results** | What you tried, the result, and whether it supports or refutes a linked hypothesis |
| **Papers of interest** | Reading list with status, relevance and notes. Exports to BibTeX |
| **Collaborators** | People involved or worth approaching, with their status (potential → active) |
| **Discussions** | Dated notes from meetings and calls, linked to a collaborator, with follow-ups |
| **Next actions & open questions** | To-dos with due dates, and questions you still need to answer |
| **Venues & funding** | Target conferences, journals and grants, with deadlines |
| **Timeline** | Work you log (with optional hours), plus automatic entries for stage changes, results and new items |

The **dashboard** shows every idea on a pipeline board by stage, plus upcoming
deadlines, next actions and recent activity across all your projects. Search
covers everything you have access to. Each project can also be exported as
Markdown.

## Sharing

Each project has its own members:

- **owner**: everything, including sharing and deleting
- **editor**: add and change content
- **viewer**: read only

People need an account before you can add them (Sharing → Add someone). People
who are not members can't see that a project exists. Members see everything in
the project, including notes on collaborators, so keep sensitive notes in a
separate project if needed.

## Running it

Requires Python 3.10 or later.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/flask --app research_tracker run          # http://127.0.0.1:5000
```

The database is a single SQLite file at `instance/research.sqlite`. Back it up
by copying that file.

### Hosting it for collaborators

To share projects with other people, run the app on a server they can reach,
for example a university VM, a small VPS, or a platform such as Fly.io,
Render or PythonAnywhere:

```bash
export RESEARCH_TRACKER_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export RESEARCH_TRACKER_DB=/srv/research/research.sqlite
.venv/bin/pip install gunicorn
.venv/bin/gunicorn -w 2 -b 0.0.0.0:8000 "research_tracker:create_app()"
```

Put it behind HTTPS (for example Caddy or nginx with Let's Encrypt). Once
everyone has an account, set `RESEARCH_TRACKER_ALLOW_REGISTRATION=0` to close
sign-ups.

| Variable | Default | Purpose |
|---|---|---|
| `RESEARCH_TRACKER_SECRET_KEY` | dev key | Signs session cookies. **Set this in production.** |
| `RESEARCH_TRACKER_DB` | `instance/research.sqlite` | Database path |
| `RESEARCH_TRACKER_ALLOW_REGISTRATION` | `1` | Set to `0` to disable sign-ups |

## Development

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

Every section is defined in `research_tracker/entities.py`. To add a field, add
a `Field(...)` there and a matching column in `schema.sql`. Forms, listings,
search and export pick it up automatically. (`schema.sql` uses
`CREATE TABLE IF NOT EXISTS`, so adding a column to an existing database needs
an `ALTER TABLE`.)
