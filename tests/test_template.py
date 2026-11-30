"""Project template: new projects start with your folder structure; activity follows the code link."""
import os
import subprocess

import pytest

from research_tracker import activity, sred, template
from research_tracker.store import Store
from test_app import Client, make_app


def test_new_project_gets_template(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    app, root = make_app(tmp_path, template=True)
    c = Client(app)
    c.get("/")  # the dashboard creates the template folder
    tpl = root / template.FOLDER
    assert (tpl / template.ABOUT).exists() and (tpl / "04_code.link").exists() and (tpl / "08_admin" / "ethics").is_dir()
    assert not list(tpl.rglob(".keep"))
    # It isn't mistaken for a project or an old project folder to adopt.
    assert "_Project template" not in c.text("/")

    key = c.new_project("Statins and delirium")
    p = root / key
    readme = (p / "README.md").read_text()
    assert readme.startswith("# Statins and delirium") and "{{" not in readme
    assert "`~/Code/statins-and-delirium`" in (p / "CLAUDE.md").read_text()
    sred_readme = (p / "07_SRED_documentation" / "README.md").read_text()
    assert "Statins and delirium" in sred_readme and "{{" not in sred_readme
    assert (p / "07_SRED_documentation" / "records" / "lab_notebook" / "_TEMPLATE.md").exists()
    assert os.path.islink(p / "04_code")
    assert os.readlink(p / "04_code") == str(tmp_path / "home" / "Code" / "statins-and-delirium")
    page = c.text(f"/p/{key}")
    assert "doesn't exist yet" in page and "Add missing template parts" not in page

    # Your own edits are never overwritten; deleted parts can be added back.
    (p / "TODO.md").write_text("mine")
    os.remove(p / "01_protocol" / "decision_log.md")
    assert "Add missing template parts" in c.text(f"/p/{key}")
    c.post(f"/p/{key}/template")
    assert (p / "TODO.md").read_text() == "mine" and (p / "01_protocol" / "decision_log.md").exists()

    # The template is yours to change: new projects follow it.
    (tpl / "09_extra").mkdir()
    (tpl / "09_extra" / "notes.txt").write_text("Project {{title}} by {{name}}")
    key2 = c.new_project("Second")
    assert (root / key2 / "09_extra" / "notes.txt").read_text() == "Project Second by Alice"


def test_template_files_dont_look_like_new_work(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    template.ensure(store)
    key = store.create_project("P")
    proj = store.project(key)
    template.apply(store, proj)
    w = activity.Watcher(str(tmp_path / "state.json"))
    assert w.scan_project(proj) == 0  # copied with the template's (old) dates
    (root / key / "01_protocol" / "study_brief_v0.1.md").write_text("new work")
    assert w.scan_project(proj) == 1


@pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0, reason="needs git")
def test_activity_follows_code_link(tmp_path):
    repo = tmp_path / "Code" / "proj"
    repo.mkdir(parents=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "A", "GIT_COMMITTER_EMAIL": "a@x"}
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, env=env)
    git("init", "-q")
    (repo / ".gitignore").write_text("output/\n")
    (repo / "cohort.py").write_text("x = 1")
    (repo / "output").mkdir()
    (repo / "output" / "table.csv").write_text("never looked at")
    git("add", ".")
    git("commit", "-qm", "Cohort script")
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Proj")
    os.symlink(repo, root / key / "04_code")
    proj = store.project(key)
    assert activity.find_repos(proj["path"]) == ["04_code"]
    files = activity.scan_files(proj["path"])
    assert "04_code/cohort.py" in files and "04_code/.gitignore" not in files
    assert not any("output" in f for f in files)
    w = activity.Watcher(str(tmp_path / "state.json"))
    w.scan_project(proj)
    events = activity.read_events(proj, "2000-01-01")
    assert any(e["kind"] == "commit" and e["repo"] == "04_code" and e["msg"] == "Cohort script" for e in events)
    assert any(e["kind"] == "file" and e["path"] == "04_code/cohort.py" for e in events)


def test_sred_documents_go_in_your_sred_folder(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    proj = store.project(store.create_project("A"))
    assert sred.folder(proj) == "SR&ED"
    (root / "a" / "07_SRED_documentation").mkdir()
    assert sred.folder(proj) == os.path.join("07_SRED_documentation", "Research Tracker")
    (root / "a" / "SR&ED").mkdir()  # documents already written there stay there
    assert sred.folder(proj) == "SR&ED"


def test_old_projects_checked_less_often(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    cur = store.create_project("Current", "", "active", "")
    old = store.create_project("Old", "", "published", "")
    w = activity.Watcher(str(tmp_path / "s.json"))
    seen = []
    w.scan_project = lambda proj, now=None: seen.append(proj["key"]) or 0
    t = 1_000_000
    for minute in range(0, 181):  # three hours, checked each minute
        w.scan_all(store, now=t + minute * 60)
    assert seen.count(cur) == 13 and seen.count(old) == 2  # every 15 minutes; every 3 hours
