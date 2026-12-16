"""Merging two projects that are really one; checking projects against their folders."""
import json
import os
import sys

from research_tracker import activity, mailimport, merge
from research_tracker.store import Store


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    new = store.create_project("Maureen TTE platelets", "", "active", "")  # made in the app, linked to Outlook
    old = root / "Maureen - Platelet threshold TTE"  # the real folder, added later as its own project
    old.mkdir()
    (old / "protocol.docx").write_text("mine")
    (old / "data notes").mkdir()
    (old / "data notes" / "n.txt").write_text("mine too")
    store.adopt_folder(str(old), "active")
    keep, other = store.project("Maureen - Platelet threshold TTE"), store.project(new)
    store.update_project(other, outlook_folder="Maureen - Platelet threshold TTE", started="2024-02-01",
                         summary="TTE in platelet transfusion thresholds")
    other = store.project(new)
    store.log(other, "Email: Echo data", kind="work", auto=False, when="2026-12-10", hours=0.25, start="09:00",
              end="09:15", source="email", activity="Data Collection")
    store.save_item(other, "papers", {"title": "Perbet 2018"})
    mailimport.record_messages(store, other, [mailimport._record("<a@x>", None, "Echo data", [], [], [])])
    activity.append_events(other, [{"t": "2026-12-10T10:00:00", "kind": "file", "path": "notes.md"}])
    return store, root, keep, other


def test_merge_moves_everything_and_keeps_your_files(tmp_path):
    store, root, keep, other = setup(tmp_path)
    r = merge.merge(store, keep, other, move_files=True)
    kept = store.project(keep["key"])
    assert store.project(other["key"]) is None  # no longer a project
    assert [t["text"] for t in store.items(kept, "timeline") if t["kind"] == "work"] == ["Email: Echo data"]
    assert any("Merged project" in t["text"] for t in store.items(kept, "timeline"))
    assert [p["title"] for p in store.items(kept, "papers")] == ["Perbet 2018"]
    assert kept["meta"]["outlook_folder"] == "Maureen - Platelet threshold TTE" and kept["started"] == "2024-02-01"
    assert kept["summary"] == "TTE in platelet transfusion thresholds"
    assert "<a@x>" in mailimport.known_ids(kept)  # its emails won't be logged twice
    assert any(e.get("path") == "maureen-tte-platelets/notes.md" for e in activity.read_events(kept, "2000"))
    # Your own files: untouched (the kept folder's) or moved in (the other's), nothing deleted.
    assert (root / "Maureen - Platelet threshold TTE" / "protocol.docx").read_text() == "mine"
    assert not (root / "maureen-tte-platelets").exists() and r["items"] >= 2


def test_merge_aside(tmp_path):
    store, root, keep, other = setup(tmp_path)
    (root / "maureen-tte-platelets" / "draft.docx").write_text("other's file")
    merge.merge(store, keep, other, move_files=False)
    assert (root / merge.ASIDE / "maureen-tte-platelets" / "draft.docx").read_text() == "other's file"
    assert merge.ASIDE not in [p["title"] for p in store.projects()]
    assert {c["name"] for c in store.candidate_folders()} == set()  # set aside: not offered as a project


def test_pages(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    app, root = make_app(tmp_path)
    c = Client(app)
    a = c.new_project("Maureen TTE platelets")
    b = c.new_project("Platelet threshold TTE (old)")
    (root / "Loose folder").mkdir()
    page = c.text("/projects/check")
    assert "Possibly the same project" in page and "Loose folder" in page and "Merge into…" in page
    assert "Your own files" in c.text(f"/projects/merge?keep={a}&other={b}")
    r = c.post("/projects/merge", {"keep": a, "other": b, "move_files": ""})
    assert r.status_code == 302 and Store([str(root)]).project(b) is None
    assert "Check projects" in c.text("/settings")
    assert c.get("/projects/merge?keep=&other=" + a).status_code == 302  # nothing chosen: back to the check page


def test_link_outlook_folder_from_check_page(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    from research_tracker import outlookfolders
    monkeypatch.setattr(outlookfolders, "STATE", str(tmp_path / "state.json"))
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("Amaral - 41018110 TBI prognostication and ML 410018110")
    page = c.text("/projects/check")
    assert 'placeholder="Outlook folder name"' in page
    c.post("/outlook-folders/link", {"folder": "Amaral - 41018110 TBI prognostication and ML", "project": key,
                                     "back": "/projects/check"})
    assert Store([str(root)]).project(key)["meta"]["outlook_folder"] == "Amaral - 41018110 TBI prognostication and ML"
    assert "Amaral - 41018110 TBI prognostication and ML" in c.text("/projects/check")


def test_reconstruct_all(tmp_path):
    import time
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    from research_tracker import reconstruct
    app, root = make_app(tmp_path)
    c = Client(app)
    a = c.new_project("One", status="active")
    b = c.new_project("Two", status="active")
    c.new_project("Old", status="published")
    assert "Reconstruct all current projects" in c.text("/projects/check")
    c.post("/projects/reconstruct-all")
    for _ in range(50):
        if not reconstruct.queue_status()["running"]:
            break
        time.sleep(0.1)
    s = Store([str(root)])
    assert reconstruct.load_state(s.project(a)).get("last") and reconstruct.load_state(s.project(b)).get("last")
    assert not reconstruct.load_state(s.project("old")).get("last")  # published: not current
    assert reconstruct.run_all_in_background(s, [s.project(a)], None, lambda p: "") == 0  # done before: skipped
