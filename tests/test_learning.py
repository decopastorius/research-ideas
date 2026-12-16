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
