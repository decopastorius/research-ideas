"""Reconstructing earlier work from Dropbox version history and git commits (Dropbox simulated)."""
import json
import os
import subprocess
import sys
from datetime import date, datetime

import pytest

from research_tracker import dropboxapi, reconstruct
from research_tracker.store import Store

NOW = datetime(2026, 12, 2, 12, 0)


class FakeDropbox:
    def __init__(self, files):
        self.files = files  # path -> [save times]
        self.asked = []

    def list_files(self, path):
        return [(p, max(ts)) for p, ts in self.files.items() if p.lower().startswith(path.lower() + "/")]

    def revisions(self, path):
        self.asked.append(path)
        return sorted(self.files[path], reverse=True)


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Maureen", "", "active", "")
    store.update_project(store.project(key), started="2025-09-01")
    return store, store.project(key)


def t(s):
    return datetime.fromisoformat(s)


def test_reconstruct_and_rebuild(tmp_path):
    store, proj = setup(tmp_path)
    base = "/Projetos/Current/maureen"
    box = FakeDropbox({
        f"{base}/01_protocol/brief.docx": [t("2026-03-02T09:30:00"), t("2026-03-02T10:15:00"), t("2026-03-09T14:00:00")],
        f"{base}/02_literature/LITERATURE_INDEX.md": [t("2026-03-02T10:40:00")],
        f"{base}/old notes.txt": [t("2025-05-01T10:00:00")],  # last saved before the period: not even asked
        f"{base}/timeline/20260302-x.md": [t("2026-03-02T10:00:00")],  # the app's own files: ignored
        f"{base}/06_results/t1.csv": [t("2026-11-25T10:00:00"), t("2026-12-01T09:00:00")],  # after 'until'
    })
    # One entry of yours in the period.
    store.log(proj, "Methods meeting", kind="work", auto=False, when="2026-03-09", hours=1, start="13:30", end="14:30",
              activity="Study Design")
    s = reconstruct.run(store, proj, date(2026, 1, 1), date(2026, 11, 20), box, base, NOW)
    assert (s["saves"], s["sessions"], s["entries"], s["noted"], s["error"]) == (4, 2, 1, 1, "")
    assert f"{base}/old notes.txt" not in box.asked
    work = sorted((x for x in store.items(proj, "timeline") if x["kind"] == "work"), key=lambda x: x["date"])
    made, yours = work
    assert (made["date"], made["start"], made["end"], made["source"], made["activity"]) == \
        ("2026-03-02", "09:15", "10:40", "reconstructed", "Study Design")
    assert "Files (from file history): changed 01_protocol/brief.docx, 02_literature/LITERATURE_INDEX.md" in made["text"]
    assert "reconstructed from file history on 2026-12-02" in made["text"]
    assert yours["text"] == "Methods meeting\nFiles (from file history): changed 01_protocol/brief.docx"
    assert "(from file history)" in yours["history"]

    # Rebuild: same result, nothing doubled; an entry you edited is kept.
    store.amend_time_entry(proj, made, {"activity": "Data Analysis"})
    s = reconstruct.run(store, proj, date(2026, 1, 1), date(2026, 11, 20), box, base, NOW)
    work = [x for x in store.items(proj, "timeline") if x["kind"] == "work"]
    assert len(work) == 2 and s["entries"] == 0  # the edited one now covers its session
    assert sum(x["text"].count("Files (from file history)") for x in work) == 2

    # Rebuild with other dates: earlier reconstructed (unedited) entries go.
    s = reconstruct.run(store, proj, date(2026, 11, 1), date(2026, 11, 30), box, base, NOW)
    assert s["entries"] == 1 and s["sessions"] == 1


@pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0, reason="needs git")
def test_commits_without_dropbox(tmp_path):
    store, proj = setup(tmp_path)
    repo = tmp_path / "Code" / "maureen"
    repo.mkdir(parents=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "A",
           "GIT_COMMITTER_EMAIL": "a@x", "GIT_AUTHOR_DATE": "2026-04-10T15:00:00", "GIT_COMMITTER_DATE": "2026-04-10T15:00:00"}
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "cohort.py").write_text("x")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "Cohort definition"], check=True, env=env)
    os.symlink(repo, os.path.join(proj["path"], "04_code"))
    s = reconstruct.run(store, proj, date(2026, 1, 1), date(2026, 11, 1), None, "", NOW)
    assert (s["commits"], s["entries"], s["dropbox"]) == (1, 1, False)
    e = [x for x in store.items(proj, "timeline") if x["kind"] == "work"][0]
    assert e["date"] == "2026-04-10" and e["activity"] == "Data Analysis" and "commits " in e["text"]


def test_default_period(tmp_path):
    store, proj = setup(tmp_path)
    assert reconstruct.default_period(proj, date(2026, 12, 2)) == (date(2026, 1, 1), date(2026, 12, 2))
    from research_tracker import activity
    activity.append_events(proj, [{"t": "2026-11-28T10:00:00", "kind": "file", "path": "a.md"}])
    assert reconstruct.default_period(proj, date(2026, 12, 2)) == (date(2026, 1, 1), date(2026, 11, 28))
    store.update_project(proj, started="2026-05-01")
    assert reconstruct.default_period(store.project(proj["key"]), date(2026, 12, 2))[0] == date(2026, 5, 1)


def test_dropbox_sign_in_link_and_pages(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    link, verifier = dropboxapi.start_sign_in()
    assert "client_id=iptkgb79jpw6qw2" in link and "token_access_type=offline" in link and "redirect_uri" not in link
    monkeypatch.setattr(dropboxapi, "TOKEN_FILE", str(tmp_path / "dropbox.json"))
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("Maureen")
    page = c.text(f"/p/{key}/reconstruct")
    assert "Reconstruct earlier work" in page and "Reconstruct</button>" in page
    assert "Reconstruct earlier work" in c.text(f"/p/{key}")
    c.get("/dropbox/connect")
    monkeypatch.setattr(dropboxapi, "_post_form", lambda url, fields: {"refresh_token": "R", "access_token": "A",
                                                                        "expires_in": 14400, "account_id": "x"})
    c.post("/dropbox/connect", {"code": "abc"})
    assert dropboxapi.connected() and json.loads((tmp_path / "dropbox.json").read_text())["refresh_token"] == "R"
    assert "connected." in c.text("/settings")


def test_confirm_automatic_entries_in_batch(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("Maureen")
    s = Store([str(root)], "Alice")
    proj = s.project(key)
    for i, src in enumerate(["reconstructed", "files", "email"]):
        s.log(proj, f"auto {src}", kind="work", auto=False, when="2026-03-0%d" % (i + 1), hours=1, start="09:00",
              end="10:00", source=src, activity="Study Design")
    s.log(proj, "mine", kind="work", auto=False, when="2026-03-05", hours=1, start="09:00", end="10:00")
    page = c.text(f"/p/{key}/timeline")
    assert "3 automatic entries to check" in page and page.count('class="confirm-box"') == 3
    ids = [t["id"] for t in s.items(proj, "timeline") if t["text"] in ("auto reconstructed", "auto files")]
    c.c.post(f"/p/{key}/timeline/confirm", data={"csrf_token": "tok", "ids": ids})
    entries = {t["text"]: t for t in s.items(proj, "timeline")}
    assert "checked and confirmed" in entries["auto reconstructed"]["history"]
    assert "checked and confirmed" in entries["auto files"]["history"] and not entries["auto email"]["history"]
    assert "1 automatic entry to check" in c.text(f"/p/{key}/timeline")
    # Confirmed entries are kept when rebuilding.
    reconstruct._save(proj, {"entries": ids})
    reconstruct.run(s, proj, date(2026, 1, 1), date(2026, 2, 1), None, "", NOW)
    assert "auto reconstructed" in {t["text"] for t in s.items(proj, "timeline")}
