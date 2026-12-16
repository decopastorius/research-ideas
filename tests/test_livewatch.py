"""Every save recorded as it happens; gaps filled in from Dropbox's version history."""
import os
import subprocess
import time
from datetime import datetime

import pytest

from research_tracker import activity, livewatch, reconstruct
from research_tracker.store import Store


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    proj = store.project(store.create_project("Maureen", "", "active", ""))
    w = activity.Watcher(str(tmp_path / "state.json"))
    w.scan_project(proj)  # the first look
    return store, proj, root / proj["key"], w


def wait_for(cond, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


@pytest.mark.skipif(livewatch.Observer is None, reason="needs watchdog")
def test_every_save_is_recorded(tmp_path):
    store, proj, p, w = setup(tmp_path)
    live = livewatch.LiveWatch()
    assert live.update(activity.watched_folders(store))
    try:
        (p / "06_results").mkdir()
        fig = p / "06_results" / "figure2.png"
        base = time.time() - 3600
        seen = []
        for i, minute in enumerate((2, 6, 11)):  # three saves a few minutes apart
            fig.write_bytes(b"png%d" % i)
            os.utime(fig, (base + minute * 60, base + minute * 60))
            assert wait_for(lambda: not livewatch.changes.empty())
            time.sleep(0.2)
            seen += livewatch.drain()
            w.record_changes(store, seen)
        events = [e for e in activity.read_events(proj, "2000") if e["path"] == "06_results/figure2.png"]
        assert len(events) == 3 and events[0].get("new") and not events[1].get("new")
        assert [e["t"][14:16] for e in events] == [datetime.fromtimestamp(base + m * 60).strftime("%M") for m in (2, 6, 11)]
        # Many notices for one save: still one event. The 15-minute check doesn't add it again.
        assert w.record_changes(store, [str(fig)] * 5) == 0
        w.last_scan.clear()
        w.scan_project(proj)
        assert len([e for e in activity.read_events(proj, "2000") if e["path"] == "06_results/figure2.png"]) == 3
    finally:
        live.stop()


def test_what_counts(tmp_path):
    store, proj, p, w = setup(tmp_path)
    now = time.time()
    (p / "01_protocol").mkdir()
    doc = p / "01_protocol" / "Draft methods.docx"
    doc.write_text("x")
    lock = p / "01_protocol" / "~$aft methods.docx"
    lock.write_text("lock")
    old = p / "01_protocol" / "old paper.pdf"
    old.write_text("x")
    os.utime(old, (now - 400 * 86400, now - 400 * 86400))  # moved in with an old date
    tl = p / "timeline" / "x.md"
    tl.parent.mkdir(exist_ok=True)
    tl.write_text("app's own")
    n = w.record_changes(store, [str(doc), str(lock), str(old), str(tl), str(p / "gone.txt")])
    evs = activity.read_events(proj, "2000")
    assert n == 2 and sorted((e["path"], bool(e.get("opened"))) for e in evs) == \
        [("01_protocol/Draft methods.docx", False), ("01_protocol/Draft methods.docx", True)]


@pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0, reason="needs git")
def test_linked_code_folder(tmp_path):
    store, proj, p, w = setup(tmp_path)
    repo = tmp_path / "Code" / "maureen"
    repo.mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / ".gitignore").write_text("output/\n")
    (repo / "output").mkdir()
    os.symlink(repo, p / "04_code")
    assert os.path.realpath(p / "04_code") in activity.watched_folders(store)
    (repo / "cohort.py").write_text("x = 1")
    (repo / "output" / "table.csv").write_text("ignored")
    w.record_changes(store, [str(repo / "cohort.py"), str(repo / "output" / "table.csv"), str(repo / ".git" / "index")])
    assert [e["path"] for e in activity.read_events(proj, "2000")] == ["04_code/cohort.py"]


class FakeDropbox:
    def __init__(self, files):
        self.files = files

    def list_files(self, path):
        return [(k, max(v)) for k, v in self.files.items() if k.lower().startswith(path.lower() + "/")]

    def revisions(self, path):
        return sorted(self.files[path], reverse=True)


def test_fill_in_from_version_history(tmp_path):
    store, proj, p, w = setup(tmp_path)
    t = datetime.fromisoformat
    activity.append_events(proj, [{"t": "2026-12-15T21:11:00", "kind": "file", "path": "06_results/figure2.png"}])
    box = FakeDropbox({"/P/maureen/06_results/figure2.png": [t("2026-12-15T21:02:00"), t("2026-12-15T21:06:30"),
                                                              t("2026-12-15T21:11:20"), t("2026-12-16T08:00:00")],
                       "/P/maureen/timeline/a.md": [t("2026-12-15T21:00:00")]})
    added = reconstruct.fill_in_project(proj, t("2026-12-15T00:00:00"), t("2026-12-16T00:00:00"), box, "/P/maureen")
    assert added == 2  # 21:02 and 21:06; 21:11 was already there; the next day and app files aren't
    evs = [e for e in activity.read_events(proj, "2000") if e["path"] == "06_results/figure2.png"]
    assert [e["t"][11:16] for e in evs] == ["21:02", "21:06", "21:11"] and evs[0]["from_history"]
    assert reconstruct.fill_in_project(proj, t("2026-12-15T00:00:00"), t("2026-12-16T00:00:00"), box, "/P/maureen") == 0


def test_gaps_ask_for_a_fill_in(tmp_path):
    store, proj, p, w = setup(tmp_path)
    asked = []
    fill = lambda s, a, b: asked.append((a, b))
    activity._fill_gaps(w, store, fill, now=1_000_000)
    time.sleep(0.2)
    assert len(asked) == 1  # yesterday, once
    activity._fill_gaps(w, store, fill, now=1_000_060)
    time.sleep(0.1)
    assert len(asked) == 1
    activity._fill_gaps(w, store, fill, now=1_000_060 + 3600)  # an hour asleep
    time.sleep(0.2)
    assert len(asked) == 2 and (asked[1][1] - asked[1][0]).total_seconds() == 3600 + 300
