"""One flow for all project folders: Outlook's answers saved in _Outlook emails/ become time entries."""
import json
import os
import sys
import time

from research_tracker import mailimport, outlookfolders
from research_tracker.store import Store


def msg(subject, received, mid, sender=("Maureen Lee", "maureen@x.org"), preview=""):
    return {"subject": subject, "receivedDateTime": received, "internetMessageId": mid, "bodyPreview": preview,
            "from": {"emailAddress": {"name": sender[0], "address": sender[1]}},
            "toRecipients": [{"emailAddress": {"name": "Andre", "address": "andre@sb.ca"}}], "ccRecipients": []}


def drop(root, folder, messages, n=[0]):
    d = root / outlookfolders.FOLDER
    d.mkdir(exist_ok=True)
    n[0] += 1
    p = d / f"20261216-{n[0]:04d}.json"
    p.write_text(json.dumps({"folder": folder, "@odata.context": "x", "value": messages}))
    old = time.time() - 60
    os.utime(p, (old, old))


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    k = store.create_project("Ketamine safety and effectiveness", "", "active", "")
    m = store.create_project("TTE for platelet transfusion threshold", "", "active", "")
    return store, root, store.project(k), store.project(m)


def test_folders_by_name_and_linked_later(tmp_path, toronto):
    store, root, ket, mau = setup(tmp_path)
    state = str(tmp_path / "state.json")
    drop(root, "Ketamine safety and effectiveness", [msg("Liver labs", "2026-12-16T14:05:00Z", "<a@x>",
                                                         preview="Cohort inclusion for the liver question")])
    drop(root, "Maureen - Platelet threshold TTE", [msg("Echo data", "2026-12-15T15:00:00.0000000Z", "<b@x>")])
    r = outlookfolders.scan(store, state)
    assert (r["emails"], r["entries"], r["unlinked"]) == (1, 1, ["Maureen - Platelet threshold TTE"])
    e = [t for t in store.items(ket, "timeline") if t.get("source") == "email"][0]
    assert (e["date"], e["start"]) == ("2026-12-16", "09:05")  # received 14:05 UTC
    assert "inclusion" not in json.dumps(store.items(ket, "timeline"))  # the first lines are never kept
    assert os.listdir(root / outlookfolders.FOLDER) == []
    assert outlookfolders.unlinked(state) == [("Maureen - Platelet threshold TTE", 1)]
    # Linking it (Edit › Outlook folder, or the dashboard): the waiting email is logged; more come in.
    store.update_project(mau, outlook_folder="Maureen - Platelet threshold TTE")
    drop(root, "Maureen - Platelet threshold TTE", [msg("RE: Echo data", "2026-12-16T16:00:00Z", "<c@x>")])
    r = outlookfolders.scan(store, state)
    assert (r["emails"], r["entries"], r["unlinked"]) == (2, 2, [])
    assert mailimport.known_ids(store.project(mau["key"])) == {"<b@x>", "<c@x>"}
    # The nightly full list repeats them: nothing doubled.
    drop(root, "Maureen - Platelet threshold TTE", [msg("Echo data", "2026-12-15T15:00:00Z", "<b@x>"),
                                                   msg("RE: Echo data", "2026-12-16T16:00:00Z", "<c@x>")])
    assert outlookfolders.scan(store, state)["entries"] == 0


def test_not_a_project(tmp_path):
    store, root, ket, mau = setup(tmp_path)
    state = str(tmp_path / "state.json")
    drop(root, "Parking lot", [msg("Misc", "2026-12-16T14:05:00Z", "<z@x>")])
    outlookfolders.scan(store, state)
    outlookfolders.ignore("Parking lot", state)
    drop(root, "Parking lot", [msg("Misc 2", "2026-12-16T15:05:00Z", "<y@x>")])
    assert outlookfolders.scan(store, state) == {"emails": 0, "entries": 0, "unlinked": []}


def test_dashboard_link(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    monkeypatch.setattr(outlookfolders, "STATE", str(tmp_path / "state.json"))
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("TTE for platelets")
    s = Store([str(root)], "Alice")
    drop(root, "Maureen - Platelet threshold TTE", [msg("Echo data", "2026-12-15T15:00:00Z", "<b@x>")])
    outlookfolders.scan(s)
    page = c.text("/")
    assert "Outlook folders to link" in page and "Maureen - Platelet threshold TTE" in page and "1 email waiting" in page
    c.post("/outlook-folders/link", {"folder": "Maureen - Platelet threshold TTE", "project": key})
    assert "Outlook folders to link" not in c.text("/")
    proj = s.project(key)
    assert proj["meta"]["outlook_folder"] == "Maureen - Platelet threshold TTE"
    assert [t["text"].split("\n")[0] for t in s.items(proj, "timeline") if t.get("source") == "email"] == ["Email: Echo data"]
    assert 'name="outlook_folder" value="Maureen - Platelet threshold TTE"' in c.text(f"/p/{key}/edit")


def test_adopting_a_folder_reconstructs_its_earlier_work(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    from research_tracker import reconstruct
    app, root = make_app(tmp_path)
    c = Client(app)
    (root / "Old study 2023").mkdir()
    (root / "Old study 2023" / "notes.txt").write_text("x")
    r = c.c.post("/adopt", data={"csrf_token": "tok", "f": ["0"], "stage-0": "active"})
    assert r.status_code == 302
    proj = Store([str(root)], "Alice").project("Old study 2023")
    for _ in range(50):
        if reconstruct.load_state(proj).get("last"):
            break
        time.sleep(0.1)
    last = reconstruct.load_state(proj)["last"]
    assert last["error"] == "" and last["dropbox"] is False  # ran (commits only: Dropbox not connected here)


def test_overview_page_and_relinking(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    monkeypatch.setattr(outlookfolders, "STATE", str(tmp_path / "state.json"))
    app, root = make_app(tmp_path)
    c = Client(app)
    ket = c.new_project("Ketamine safety and effectiveness")
    mau = c.new_project("TTE for platelets")
    s = Store([str(root)], "Alice")
    drop(root, "Ketamine safety and effectiveness", [msg("A", "2026-12-15T15:00:00Z", "<a@x>")])
    drop(root, "Maureen - Platelet threshold TTE", [msg("B", "2026-12-15T15:00:00Z", "<b@x>")])
    drop(root, "Holding notes", [msg("C", "2026-12-15T15:00:00Z", "<c@x>")])
    outlookfolders.scan(s)
    page = c.text("/outlook-folders")
    assert "same name" in page and "not linked: emails wait" in page
    c.post("/outlook-folders/link", {"folder": "Maureen - Platelet threshold TTE", "project": mau, "back": "/outlook-folders"})
    c.post("/outlook-folders/link", {"folder": "Holding notes", "project": "_ignore"})
    rows = {f["name"]: f for f in outlookfolders.overview(s)}
    assert rows["Maureen - Platelet threshold TTE"]["project"]["key"] == mau and rows["Maureen - Platelet threshold TTE"]["how"] == "chosen"
    assert rows["Holding notes"]["how"] == "not a project" and rows["Ketamine safety and effectiveness"]["how"] == "name"
    # Moving a folder to another project: it leaves the first one.
    c.post("/outlook-folders/link", {"folder": "Maureen - Platelet threshold TTE", "project": ket})
    assert s.project(mau)["meta"].get("outlook_folder", "") == "" and s.project(ket)["meta"]["outlook_folder"]
