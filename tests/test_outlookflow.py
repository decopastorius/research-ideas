"""Time entries into a New Outlook calendar through a flow that's sent only the changes."""
import json
import os
from datetime import date

from research_tracker import outlookflow
from research_tracker.store import Store


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    proj = store.project(store.create_project("Maureen", "", "active", ""))
    return store, proj, root, str(tmp_path / "state.json")


def flow_runs(root, todo, next_id=[100]):
    """What the flow does: a receipt per created/updated/deleted event."""
    folder = root / outlookflow.RECEIPTS
    for ev in todo["create"]:
        next_id[0] += 1
        (folder / f"{ev['key']}~1.txt").write_text(f"EVT{next_id[0]}|{ev['sig']}")
    for ev in todo["update"]:
        (folder / f"{ev['key']}~2.txt").write_text(f"{ev['event_id']}|{ev['sig']}")
    for ev in todo["delete"]:
        (folder / f"{ev['key']}~3.deleted").write_text("")


def test_only_changes_are_sent(tmp_path):
    store, proj, root, state = setup(tmp_path)
    today = date(2026, 12, 1)
    store.log(proj, "Reviewing methods papers", kind="work", auto=False, when="2026-12-01", hours=3.07,
              start="07:26", end="10:29", activity="Study Design", source="timer")
    store.log(proj, "Reading", kind="work", auto=False, when="2026-11-30", hours=2)
    store.log(proj, "Long ago", kind="work", auto=False, when="2026-06-01", hours=1, start="09:00", end="10:00")
    todo = outlookflow.sync(store, state, today)
    assert [e["subject"] for e in todo["create"]] == ["Maureen: Work (2 h)", "Maureen: Study Design (3.07 h)"]
    assert todo["create"][1]["start"] == "2026-12-01T07:26:00" and todo["create"][0]["start"] == "2026-11-30T09:00:00"
    assert todo["update"] == [] and todo["delete"] == []  # the June entry is older than 60 days: not sent
    assert json.loads((root / outlookflow.FILE).read_text()) == todo
    flow_runs(root, todo)

    # The flow ran: nothing left to do.
    todo = outlookflow.sync(store, state, today)
    assert todo == {"create": [], "update": [], "delete": []}
    assert os.listdir(root / outlookflow.RECEIPTS) == []  # receipts taken in and removed

    # One edit, one deletion, one new entry: exactly those.
    entries = {t["text"]: t for t in store.items(proj, "timeline") if t["kind"] == "work"}
    store.amend_time_entry(proj, entries["Reviewing methods papers"], {"end": "10:45", "hours": 3.32})
    store.delete_item(entries["Reading"])
    store.log(proj, "Analysis", kind="work", auto=False, when="2026-12-01", hours=1, start="13:00", end="14:00",
              activity="Data Analysis")
    todo = outlookflow.sync(store, state, today)
    assert [e["subject"] for e in todo["create"]] == ["Maureen: Data Analysis (1 h)"]
    assert [(e["subject"], e["end"], e["event_id"]) for e in todo["update"]] == \
        [("Maureen: Study Design (3.32 h)", "2026-12-01T10:45:00", "EVT102")]
    assert [e["event_id"] for e in todo["delete"]] == ["EVT101"]
    flow_runs(root, todo)
    assert outlookflow.sync(store, state, today) == {"create": [], "update": [], "delete": []}

    # An entry ageing out of the 60 days stays in Outlook (it isn't deleted).
    assert outlookflow.sync(store, state, date(2027, 6, 1)) == {"create": [], "update": [], "delete": []}


def test_unreadable_folders_never_delete(tmp_path):
    assert outlookflow.sync(Store([str(tmp_path / "missing")], "Me"), str(tmp_path / "s.json")) is None
