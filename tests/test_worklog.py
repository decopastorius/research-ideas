"""The day's time entries and the files behind them, written into the lab notebook."""
import os
import time
from datetime import date

from research_tracker import activity, pdfnotes, worklog
from research_tracker.store import Store


def test_work_log_lists_entries_with_their_files(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Ketamine")
    proj = store.project(key)
    (root / key / pdfnotes.LAB_NOTEBOOK).mkdir(parents=True)
    store.log(proj, "Drafted study brief v0.2", kind="work", auto=False, when="2026-12-01", hours=1.5,
              start="09:00", end="10:30", activity="Study Design", source="timer")
    store.log(proj, "Email: REB amendment\nWith: Joe", kind="work", auto=False, when="2026-12-01", hours=0.25,
              start="11:15", end="11:30", source="email")
    activity.append_events(proj, [
        {"t": "2026-12-01T09:20:00", "kind": "file", "path": "01_protocol/study_brief_v0.2.md", "new": True},
        {"t": "2026-12-01T10:05:00", "kind": "file", "path": "01_protocol/decision_log.md"},
        {"t": "2026-12-01T10:10:00", "kind": "file", "path": "02_literature/Amer 2021.docx", "opened": True},
        {"t": "2026-12-01T10:20:00", "kind": "commit", "repo": "04_code", "hash": "abc123", "msg": "Cohort filter"},
        {"t": "2026-12-01T15:00:00", "kind": "file", "path": "05_sandbox/explore.py"},
    ])
    activity.write_sessions(proj, today=date(2026, 12, 1))
    path = worklog.write_day(store, proj, "2026-12-01")
    text = open(path).read()
    assert path.endswith("lab_notebook/2026-12-01_work-log.md")
    assert "**Time recorded:** 1.75 h in 2 entries." in text
    assert "## 09:00–10:30 · Study Design, 1.5 h\n\nDrafted study brief v0.2" in text
    assert "- Created: [01_protocol/study_brief_v0.2.md](<../../../01_protocol/study_brief_v0.2.md>) (09:20)" in text
    assert "- Changed: [01_protocol/decision_log.md](<../../../01_protocol/decision_log.md>) (10:05)" in text
    assert "- Opened: [02_literature/Amer 2021.docx](<../../../02_literature/Amer 2021.docx>) (10:10)" in text
    assert "- Commit `abc123` (10:20, 04_code): Cohort filter" in text
    assert "## 11:15–11:30 · Activity not chosen yet, 0.25 h" in text and "- Recorded by: email" in text
    assert "## Work without a time entry" in text and "### 15:00–15:00" in text and "05_sandbox/explore.py" in text
    # Rewritten only when something changes; and the app's own notebook files never count as your work.
    mtime = os.path.getmtime(path)
    time.sleep(0.01)
    worklog.write_day(store, proj, "2026-12-01")
    assert os.path.getmtime(path) == mtime
    assert all("work-log" not in p for p in activity.scan_files(proj["path"]))
    assert worklog.write_day(store, proj, "2026-11-30") is None  # nothing that day: no file


def test_scan_keeps_work_log_current(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("P")
    proj = store.project(key)
    today = date.today().isoformat()
    store.log(proj, "Analysis", kind="work", auto=False, when=today, hours=1, start="00:00", end="23:59",
              activity="Data Analysis")
    w = activity.Watcher(str(tmp_path / "s.json"))
    w.scan_project(proj, store=store)
    (root / key / "results.csv").write_text("x")
    w.scan_project(proj, store=store)
    text = (root / key / pdfnotes.FALLBACK / f"{today}_work-log.md").read_text()
    assert "· Data Analysis, 1 h" in text and "- Created: [results.csv]" in text
