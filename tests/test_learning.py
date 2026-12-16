"""Activity suggestions learn from your corrections."""
from datetime import datetime

from research_tracker import activity, classify, learning
from research_tracker.store import Store

NOW = datetime(2026, 12, 16, 18, 0)


def setup(tmp_path, *names):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    return store, [store.project(store.create_project(n, "", "active", "")) for n in names]


def work_on(store, proj, note, start, end, *files):
    store.log(proj, note, kind="work", auto=False, when="2026-12-16", hours=1, start=start, end=end, source="timer")
    activity.append_events(proj, [{"t": f"2026-12-16T{t}:00", "kind": "file", "path": p} for t, p in files])
    classify.apply(store, proj, NOW)
    return next(t for t in store.items(proj, "timeline") if t["text"] == note)


def test_a_correction_changes_later_suggestions(tmp_path):
    store, (maureen, other) = setup(tmp_path, "Maureen", "Other")
    # Notebooks named "explore_*" in 06_results look like results at first...
    e = work_on(store, maureen, "Session 1 (timer)", "09:00", "10:00", ("09:30", "06_results/explore_tte.ipynb"))
    assert e["activity"] == "Preliminary Results"
    # ...but you say it's modelling work. Twice.
    learning.learn(store, maureen, e, "Statistical/Mathematical Modeling")
    e2 = work_on(store, maureen, "Session 2 (timer)", "10:30", "11:30", ("11:00", "06_results/explore_tte.ipynb"))
    learning.learn(store, maureen, e2, "Statistical/Mathematical Modeling")
    e3 = work_on(store, maureen, "Session 3 (timer)", "12:00", "13:00", ("12:30", "06_results/explore_tte.ipynb"))
    assert e3["activity"] == "Statistical/Mathematical Modeling"
    # Learned mostly for that project: in another project, the same evidence still says results.
    o = work_on(store, other, "Elsewhere (timer)", "09:00", "10:00", ("09:30", "06_results/figure.png"))
    assert o["activity"] == "Preliminary Results"
    s = learning.stats(store, now=NOW)
    assert (s["kept"], s["changed"]) == (1, 1)  # after one correction, the second suggestion was already right
    pats = learning.patterns(store)
    assert any(p[2] == "Statistical/Mathematical Modeling" and p[3] > 0 for p in pats)
    learning.reset(store)
    assert learning.patterns(store) == [] and learning.load(store, maureen) == {}


def test_confirming_reinforces_and_counts(tmp_path):
    store, (p,) = setup(tmp_path, "P")
    e = work_on(store, p, "Reading (timer)", "09:00", "10:00", ("09:30", "02_literature/a.pdf"))
    learning.learn(store, p, e, e["activity"], confirmed=True)
    s = learning.stats(store, now=NOW)
    assert (s["kept"], s["changed"], s["share_kept"]) == (1, 0, 1.0)


def test_auto_confirm_waits_a_day_and_only_when_confident(tmp_path):
    store, (p,) = setup(tmp_path, "P")
    store.log(p, "Sure", kind="work", auto=False, when="2026-12-14", hours=1, start="09:00", end="10:00", source="timer",
              activity="Study Design", activity_by="auto", activity_why="files in 02_literature (high confidence)")
    store.log(p, "Unsure", kind="work", auto=False, when="2026-12-14", hours=1, start="11:00", end="12:00", source="timer",
              activity="Data Analysis", activity_by="auto", activity_why="code changes (low confidence)")
    store.log(p, "Recent", kind="work", auto=False, when="2026-12-16", hours=1, start="09:00", end="10:00", source="timer",
              activity="Study Design", activity_by="auto", activity_why="files in 02_literature (high confidence)")
    assert classify.auto_confirm(store, p, NOW) == 1
    by = {t["text"]: t for t in store.items(p, "timeline")}
    assert "confirmed automatically (Study Design, high confidence)" in by["Sure"]["history"]
    assert not by["Unsure"]["history"] and not by["Recent"]["history"]


def test_learned_page(tmp_path):
    import os
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    app, root = make_app(tmp_path)
    c = Client(app)
    c.new_project("Maureen")
    page = c.text("/learned")
    assert "How often they're right" in page and "No suggestions reviewed yet" in page
    c.post("/learned", {"auto_confirm": "1"})
    import json
    assert json.loads((tmp_path / "settings-Alice.json").read_text())["auto_confirm"] is True
    assert "See and change" in c.text("/settings")


def test_time_sheet_explains_how_activities_were_assigned(tmp_path):
    from docx import Document
    from research_tracker import sred
    store, (p,) = setup(tmp_path, "P")
    store.update_project(p, sred=True)
    p = store.project(p["key"])
    store.log(p, "Chosen", kind="work", auto=False, when="2026-11-02", hours=1, start="09:00", end="10:00",
              activity="Data Analysis")
    store.log(p, "Suggested", kind="work", auto=False, when="2026-11-03", hours=1, start="09:00", end="10:00",
              activity="Study Design", activity_by="auto", activity_why="files in 02_literature (high confidence)")
    sred.generate(store, p, 2026)
    doc = Document(str(tmp_path / "root" / "p" / "SR&ED" / "2026" / "271 Time sheet 2026.docx"))
    text = "\n".join(x.text for x in doc.paragraphs) + "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    assert "How activities were assigned" in text and "suggested by Research Tracker from the work recorded" in text
    assert "Study Design †" in text and "Suggested, not yet reviewed" in text
