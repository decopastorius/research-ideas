"""Automatic updates: a downloaded ZIP folder becomes a checkout and follows the project."""
import os
import shutil
import subprocess

import pytest

import updater

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), *args], check=True, env=ENV, capture_output=True)


def commit(repo, name, text, msg):
    (repo / name).write_text(text)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", msg)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "HOME", str(tmp_path / "home"))
    monkeypatch.setattr(updater, "OPT_OUT", str(tmp_path / "home" / "no-auto-update"))
    monkeypatch.setattr(updater, "INFO", str(tmp_path / "home" / "update.json"))
    remote = tmp_path / "github"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "claude/branch")
    commit(remote, "run.py", "v1", "first")
    install = tmp_path / "Research Tracker"  # what unzipping the download gives you: files, no .git
    install.mkdir()
    (install / "run.py").write_text("v1")
    return remote, install


def test_zip_install_is_converted_then_follows_updates(setup):
    remote, install = setup
    r = updater.update(str(install), url=str(remote))
    assert r["error"] is None and r["updated"] and (install / ".git").exists()
    assert updater.update(str(install), url=str(remote))["updated"] is False  # nothing new
    commit(remote, "run.py", "v2", "fix")
    (install / "my-notes.txt").write_text("keep me")  # a file of yours in the folder is left alone
    r = updater.update(str(install), url=str(remote))
    assert r["updated"] and (install / "run.py").read_text() == "v2" and (install / "my-notes.txt").exists()
    info = updater.version_info(str(install))
    assert info["version"] == r["version"] and info["updated"] and info["auto"]


def test_opt_out_and_offline(setup):
    remote, install = setup
    os.makedirs(updater.HOME, exist_ok=True)
    open(updater.OPT_OUT, "w").close()
    assert updater.update(str(install), url=str(remote))["updated"] is False
    os.remove(updater.OPT_OUT)
    r = updater.update(str(install), url=str(remote) + "-missing")  # GitHub unreachable: no harm done
    assert r["updated"] is False and r["error"] and (install / "run.py").read_text() == "v1"


def test_update_button(tmp_path, monkeypatch):
    import json
    import research_tracker.views as views
    from research_tracker import create_app
    root = tmp_path / "Projects"
    root.mkdir()
    settings = tmp_path / "s.json"
    settings.write_text(json.dumps({"name": "A", "roots": [str(root)]}))
    app = create_app({"TESTING": True, "SETTINGS_PATH": str(settings)})
    c = app.test_client()
    with c.session_transaction() as s:
        s["csrf_token"] = "t"
    assert b"Check for updates now" in c.get("/settings").data
    restarted = []
    monkeypatch.setattr(views, "restart_soon", lambda: restarted.append(True))
    monkeypatch.setattr(updater, "update", lambda folder, url=None, force=False: {"updated": False, "version": "abc1234", "error": None})
    r = c.post("/update", data={"csrf_token": "t"}, follow_redirects=True)
    assert b"up to date (version abc1234)" in r.data and not restarted
    monkeypatch.setattr(updater, "update", lambda folder, url=None, force=False: {"updated": True, "version": "def5678", "error": None})
    r = c.post("/update", data={"csrf_token": "t"})
    import time
    time.sleep(0.2)
    assert b"Updated to version def5678" in r.data and restarted
