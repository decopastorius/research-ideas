"""File activity becomes part of the time record: its own entry, or details in the entry that covers it."""
from datetime import datetime

from research_tracker import activity, autolog, overlap
from research_tracker.store import Store

NOW = datetime(2026, 12, 2, 18, 0)


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    return store, store.project(store.create_project("Maureen", "", "active", ""))


def events(proj, evs):
    activity.append_events(proj, evs)
    activity.write_sessions(proj, today=NOW.date())


def work(store, proj):
    return sorted((t for t in store.items(proj, "timeline") if t["kind"] == "work"), key=lambda t: (t["date"], t["start"]))


def test_work_without_an_entry_gets_one(tmp_path):
    store, proj = setup(tmp_path)
    events(proj, [
        {"t": "2026-12-02T09:10:00", "kind": "file", "path": "01_protocol/study_brief_v0.3.md", "new": True},
        {"t": "2026-12-02T09:50:00", "kind": "file", "path": "01_protocol/decision_log.md"},
        {"t": "2026-12-02T10:20:00", "kind": "file", "path": "02_literature/Perbet 2018.docx", "opened": True},
        {"t": "2026-12-02T15:00:00", "kind": "file", "path": "06_results/table1.csv"},  # a single save
    ])
    assert autolog.apply(store, proj, NOW) == (2, 0)
    w = work(store, proj)
    # From 15 minutes before the first save to the last; a single save is the 15 minutes before it.
    assert [(t["start"], t["end"], t["hours"], t["activity"], t["source"]) for t in w] == [
        ("08:55", "10:20", 1.42, "Study Design", "files"), ("14:45", "15:00", 0.25, "Preliminary Results", "files")]
    assert ("Files (from file activity): created 01_protocol/study_brief_v0.3.md; changed 01_protocol/decision_log.md; "
            "opened 02_literature/Perbet 2018.docx") in w[0]["text"]
    assert autolog.apply(store, proj, NOW) == (0, 0)  # nothing new: nothing changes

    # The session goes on (another save within the hour): its entry grows.
    events(proj, [{"t": "2026-12-02T11:00:00", "kind": "file", "path": "01_protocol/decision_log.md"}])
    assert autolog.apply(store, proj, NOW) == (1, 0)
    assert work(store, proj)[0]["end"] == "11:00"

    # Deleted: not made again. Edited: yours, left alone.
    store.delete_item(work(store, proj)[1])
    first = work(store, proj)[0]
    store.amend_time_entry(proj, first, {"activity": "Data Analysis"})
    events(proj, [{"t": "2026-12-02T11:20:00", "kind": "file", "path": "01_protocol/decision_log.md"}])
    autolog.apply(store, proj, NOW)
    w = work(store, proj)
    assert len(w) == 1 and w[0]["activity"] == "Data Analysis" and w[0]["end"] == "11:00"


def test_details_go_into_your_entry(tmp_path):
    store, proj = setup(tmp_path)
    store.log(proj, "Reviewing methods papers", kind="work", auto=False, when="2026-12-02", hours=3,
              start="08:00", end="11:00", activity="Study Design", source="timer")
    events(proj, [
        {"t": "2026-12-02T08:30:00", "kind": "file", "path": "02_literature/LITERATURE_INDEX.md"},
        {"t": "2026-12-02T10:00:00", "kind": "commit", "repo": "04_code", "hash": "abc123", "msg": "Cohort filter"},
    ])
    assert autolog.apply(store, proj, NOW) == (0, 1)
    t = work(store, proj)
    assert len(t) == 1
    assert t[0]["text"] == ("Reviewing methods papers\nFiles (from file activity): changed 02_literature/LITERATURE_INDEX.md; "
                            "commits abc123 Cohort filter")
    assert "by Research Tracker: listed the files worked on" in t[0]["history"]
    assert t[0]["start"] == "08:00" and t[0]["hours"] == 3  # your times untouched
    assert autolog.apply(store, proj, NOW) == (0, 0)  # listed once
    # A later save in the same window updates the same line (not a second one).
    events(proj, [{"t": "2026-12-02T10:40:00", "kind": "file", "path": "01_protocol/decision_log.md"}])
    autolog.apply(store, proj, NOW)
    text = work(store, proj)[0]["text"]
    assert text.count("Files (from file activity)") == 1 and "01_protocol/decision_log.md" in text


def test_time_you_log_later_takes_over(tmp_path):
    store, proj = setup(tmp_path)
    events(proj, [{"t": "2026-12-02T09:10:00", "kind": "file", "path": "05_sandbox/explore.py"},
                  {"t": "2026-12-02T09:40:00", "kind": "file", "path": "05_sandbox/explore.py"}])
    autolog.apply(store, proj, NOW)
    assert [t["source"] for t in work(store, proj)] == ["files"]
    store.log(proj, "Exploring exposure definitions", kind="work", auto=False, when="2026-12-02", hours=1.5,
              start="09:00", end="10:30", activity="Experimentation")
    overlap.reconcile(store, proj)
    autolog.apply(store, proj, NOW)
    w = work(store, proj)
    assert len(w) == 1 and w[0]["text"].startswith("Exploring exposure definitions\nFiles (from file activity): changed 05_sandbox/explore.py")


def test_activity_suggestions():
    s = lambda *paths, commits=0: autolog.suggest_activity(
        {"files": [{"path": p} for p in paths], "commits": [{}] * commits})
    assert s("01_protocol/a.md") == "Study Design"
    assert s("04_code/x.py", commits=2) == "Data Analysis"
    assert s("08_admin/ethics/reb.pdf") == "Non-SR&ED"
    assert s("manuscript/draft.docx") == "Non-SR&ED"
    assert s("notes.txt") == "Study Design"


def test_starts_when_a_document_was_opened(tmp_path):
    store, proj = setup(tmp_path)
    events(proj, [
        {"t": "2026-12-02T13:02:00", "kind": "file", "path": "manuscript/Methods.docx", "opened": True},
        {"t": "2026-12-02T13:50:00", "kind": "file", "path": "manuscript/Methods.docx"},
    ])
    autolog.apply(store, proj, NOW)
    t = work(store, proj)[0]
    assert (t["start"], t["end"]) == ("13:02", "13:50")


def test_never_reaches_back_into_your_entry(tmp_path):
    store, proj = setup(tmp_path)
    store.log(proj, "Meeting", kind="work", auto=False, when="2026-12-02", hours=1, start="09:00", end="10:00",
              activity="Study Design")
    events(proj, [{"t": "2026-12-02T10:20:00", "kind": "file", "path": "01_protocol/notes.md"},  # 15 min before: 10:05
                  {"t": "2026-12-02T11:00:00", "kind": "file", "path": "01_protocol/notes.md"}])
    autolog.apply(store, proj, NOW)
    overlap.reconcile(store, proj)
    w = work(store, proj)
    assert [(t["start"], t["end"]) for t in w] == [("09:00", "10:00"), ("10:05", "11:00")]
