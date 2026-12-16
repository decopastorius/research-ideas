"""Activities suggested from the work actually recorded during an entry."""
import os
import subprocess
from datetime import datetime

import pytest

from research_tracker import activity, classify
from research_tracker.store import Store

NOW = datetime(2026, 12, 16, 18, 0)


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    return store, store.project(store.create_project("Maureen", "", "active", ""))


def timer(store, proj, note, start="09:00", end="11:00", activity_=""):
    store.log(proj, note, kind="work", auto=False, when="2026-12-16", hours=2, start=start, end=end, source="timer",
              activity=activity_)
    return [t for t in store.items(proj, "timeline") if t["text"] == note][0]


def saves(proj, *evs):
    activity.append_events(proj, [{"t": f"2026-12-16T{t}:00", "kind": "file", "path": p} for t, p in evs])


def entry(store, proj, note):
    return [t for t in store.items(proj, "timeline") if t["text"] == note][0]


def test_reading_papers_is_study_design(tmp_path):
    store, proj = setup(tmp_path)
    timer(store, proj, "Working on Maureen (timer)")
    saves(proj, ("09:20", "02_literature/Perbet 2018.pdf"), ("09:55", "02_literature/Amer 2021.pdf"),
          ("10:40", "02_literature/LITERATURE_INDEX.md"))
    assert classify.apply(store, proj, NOW) == 1
    e = entry(store, proj, "Working on Maureen (timer)")
    assert (e["activity"], e["activity_by"]) == ("Study Design", "auto")
    assert "files in 02_literature" in e["activity_why"] and "confidence" in e["activity_why"]
    assert classify.apply(store, proj, NOW) == 0  # nothing new: unchanged


def test_your_choice_is_never_changed(tmp_path):
    store, proj = setup(tmp_path)
    timer(store, proj, "Meeting", activity_="Non-SR&ED")
    saves(proj, ("09:20", "02_literature/Perbet 2018.pdf"))
    classify.apply(store, proj, NOW)
    assert entry(store, proj, "Meeting")["activity"] == "Non-SR&ED"


def test_not_until_the_entry_has_settled(tmp_path):
    store, proj = setup(tmp_path)
    timer(store, proj, "Ongoing", start="17:00", end="17:50")
    classify.apply(store, proj, NOW)
    assert entry(store, proj, "Ongoing")["activity"] == ""


@pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0, reason="needs git")
@pytest.mark.parametrize("code,msg,expected", [
    ("cohort = adt.filter(icu == 1).merge(hospitalization, on='id')\nexclusion = age < 18", "Cohort filter", "Data Collection"),
    ("fit = coxph(Surv(time, event) ~ ketamine + age, data=d)\nweights = ipw(d)", "Weighted model", "Statistical/Mathematical Modeling"),
    ("def test_episodes():\n    assert len(episodes) == 3", "Tests for episode building", "Testing"),
    ("ggplot(d, aes(x, y)) + geom_line()\nggsave('figure2.png')", "Figure 2", "Preliminary Results"),
])
def test_what_the_code_does(tmp_path, code, msg, expected):
    store, proj = setup(tmp_path)
    repo = tmp_path / "Code" / "maureen"
    repo.mkdir(parents=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "A",
           "GIT_COMMITTER_EMAIL": "a@x", "GIT_AUTHOR_DATE": "2026-12-16T10:00:00", "GIT_COMMITTER_DATE": "2026-12-16T10:00:00"}
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, env=env)
    git("init", "-q")
    (repo / "step.py").write_text("# start\n")
    git("add", ".")
    git("commit", "-qm", "init")
    (repo / "step.py").write_text("# start\n" + code + "\n")
    git("commit", "-qam", msg)
    h = git("rev-parse", "--short", "HEAD").stdout.decode().strip()
    os.symlink(repo, os.path.join(proj["path"], "04_code"))
    timer(store, proj, "Working on Maureen (timer)")
    activity.append_events(proj, [{"t": "2026-12-16T09:40:00", "kind": "file", "path": "04_code/step.py"},
                                  {"t": "2026-12-16T10:00:00", "kind": "commit", "repo": "04_code", "hash": h, "msg": msg}])
    classify.apply(store, proj, NOW)
    assert entry(store, proj, "Working on Maureen (timer)")["activity"] == expected


def test_your_note_and_habits(tmp_path):
    store, proj = setup(tmp_path)
    timer(store, proj, "Reviewing methods papers")  # no files: your words decide
    classify.apply(store, proj, NOW)
    assert entry(store, proj, "Reviewing methods papers")["activity"] == "Study Design"
    store.log(proj, "Analysis", kind="work", auto=False, when="2026-12-15", hours=3, start="09:00", end="12:00",
              activity="Data Analysis")
    store.log(proj, "Working on Maureen (timer)", kind="work", auto=False, when="2026-12-16", hours=1, start="13:00",
              end="14:00", source="timer")  # nothing to go on: what you've been doing lately
    classify.apply(store, proj, NOW)
    e = entry(store, proj, "Working on Maureen (timer)")
    assert e["activity"] == "Data Analysis" and "lately" in e["activity_why"]


def test_page_shows_the_suggestion(tmp_path):
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("Maureen")
    s = Store([str(root)], "Alice")
    proj = s.project(key)
    s.log(proj, "Work", kind="work", auto=False, when="2026-12-16", hours=1, start="09:00", end="10:00", source="timer",
          activity="Study Design", activity_by="auto", activity_why="files in 02_literature (high confidence)")
    page = c.text(f"/p/{key}/timeline")
    assert "Activity suggested: files in 02_literature (high confidence)" in page and "1 entry to check" in page
    e = [t for t in s.items(proj, "timeline") if t["kind"] == "work"][0]
    c.post(f"/p/{key}/timeline/{e['id']}/edit", {"date": "2026-12-16", "activity": "Data Analysis", "start": "09:00",
                                                 "end": "10:00", "hours": "1", "text": "Work"})
    e = [t for t in s.items(s.project(key), "timeline") if t["kind"] == "work"][0]
    assert e["activity"] == "Data Analysis" and e["activity_by"] == "" and "activity: Study Design → Data Analysis" in e["history"]
