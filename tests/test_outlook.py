"""Writing time entries into an Outlook for Mac calendar: planning and bookkeeping, with a fake Outlook."""
from datetime import date, datetime

from research_tracker import outlook
from research_tracker.store import Store


class FakeOutlook:
    """Stands in for run_script: keeps events in a dict, hands out ids, can fail chosen entries."""

    def __init__(self):
        self.events, self.next_id, self.calls, self.fail = {}, 100, [], set()

    def __call__(self, calendar, ops):
        self.calls.append(ops)
        ids = []
        for op, eid, oid, fields in ops:
            if fields and fields[0] in self.fail:
                ids.append("!")
            elif op == "delete":
                self.events.pop(oid, None)
                ids.append("-")
            elif op == "update" and oid in self.events:
                self.events[oid] = fields
                ids.append(oid)
            else:
                self.next_id += 1
                self.events[str(self.next_id)] = fields
                ids.append(str(self.next_id))
        return ids, "boom" if "!" in ids else ""


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Ketamine safety", "", "active", "")
    return store, store.project(key)


def test_event_fields():
    subj, s, e, all_day, body = outlook.event_fields(
        {"date": "2026-11-30", "start": "08:34", "end": "09:57", "hours": 1.38, "activity": "Study Design",
         "text": "Protocol <draft>\nsecond", "source": "timer"}, "Ketamine")
    assert subj == "Ketamine: Study Design (1.38 h)"
    assert (s, e, all_day) == (datetime(2026, 11, 30, 8, 34), datetime(2026, 11, 30, 9, 57), False)
    assert body == "Protocol &lt;draft&gt;<br>second<br>Logged in Research Tracker (timer)"
    # crossing midnight, and no times at all
    _, s, e, _, _ = outlook.event_fields({"date": "2026-11-12", "start": "23:30", "end": "", "hours": 1.5}, "P")
    assert e == datetime(2026, 11, 13, 1, 0)
    _, s, e, all_day, _ = outlook.event_fields({"date": "2026-11-11", "hours": 2}, "P")
    assert all_day and (s, e) == (datetime(2026, 11, 11), datetime(2026, 11, 12))
    assert outlook._args(outlook.event_fields({"date": "2026-11-11", "hours": 2}, "P"))[1:12] == \
        ["2026", "11", "11", "0", "0", "2026", "11", "12", "0", "0", "1"]


def test_sync_creates_updates_deletes(tmp_path):
    store, proj = setup(tmp_path)
    state = str(tmp_path / "state.json")
    fake = FakeOutlook()
    today = date(2026, 11, 30)
    store.log(proj, "Protocol", kind="work", auto=False, hours=1.5, when="2026-11-30", start="08:30", end="10:00", activity="Study Design")
    store.log(proj, "Meeting", kind="work", auto=False, hours=1, when="2026-11-29", activity="Non-SR&ED")

    r = outlook.sync(store, "SR&ED time", state, fake, today)
    assert (r["created"], r["updated"], r["deleted"], r["error"]) == (2, 0, 0, "")
    assert sorted(f[0] for f in fake.events.values()) == ["Ketamine safety: Non-SR&ED (1 h)", "Ketamine safety: Study Design (1.5 h)"]

    # Nothing changed: Outlook isn't asked to do anything.
    outlook.sync(store, "SR&ED time", state, fake, today)
    assert len(fake.calls) == 1

    # A corrected entry updates its own event; a deleted one is removed.
    entries = {t["text"]: t for t in store.items(proj, "timeline") if t["kind"] == "work"}
    store.amend_time_entry(proj, entries["Protocol"], {"end": "10:30", "hours": 2.0})
    store.delete_item(entries["Meeting"])
    r = outlook.sync(store, "SR&ED time", state, fake, today)
    assert (r["created"], r["updated"], r["deleted"]) == (0, 1, 1)
    assert [f[0] for f in fake.events.values()] == ["Ketamine safety: Study Design (2 h)"]
    assert outlook.last_result(state)["updated"] == 1


def test_sync_is_safe(tmp_path):
    store, proj = setup(tmp_path)
    state = str(tmp_path / "state.json")
    fake = FakeOutlook()
    today = date(2026, 11, 30)
    store.log(proj, "Old work", kind="work", auto=False, hours=1, when="2025-11-01", start="09:00", end="10:00", activity="Testing")
    store.log(proj, "New work", kind="work", auto=False, hours=1, when="2026-11-30", start="09:00", end="10:00", activity="Testing")
    outlook.sync(store, "SR&ED time", state, fake, date(2026, 10, 1))
    assert len(fake.events) == 2
    # An entry that has aged out of the window keeps its event.
    outlook.sync(store, "SR&ED time", state, fake, today)
    assert len(fake.events) == 2
    # Folders that can't be read never empty the calendar.
    unreadable = Store([str(tmp_path / "missing")], "Me")
    outlook.sync(unreadable, "SR&ED time", state, fake, today)
    assert len(fake.events) == 2
    # A failed entry is retried next time rather than forgotten (no duplicates either).
    store.log(proj, "Flaky", kind="work", auto=False, hours=1, when="2026-11-30", start="11:00", end="12:00", activity="Testing")
    fake.fail = {"Ketamine safety: Testing (1 h)"}
    r = outlook.sync(store, "SR&ED time", state, fake, today)
    assert r["created"] == 0 and "couldn't be written" in r["error"] and "boom" in r["error"]
    fake.fail = set()
    r = outlook.sync(store, "SR&ED time", state, fake, today)
    assert r["created"] == 1 and len(fake.events) == 3
    # Choosing another calendar starts afresh there.
    other = FakeOutlook()
    r = outlook.sync(store, "Other", state, other, today)
    assert r["created"] == 2 and len(other.events) == 2


def test_no_calendar_chosen_does_nothing(tmp_path):
    store, _ = setup(tmp_path)
    assert outlook.sync(store, "", str(tmp_path / "s.json"), FakeOutlook()) is None
    assert outlook.sync_if_ready(store, "") is None


def test_settings_and_dashboard(tmp_path, monkeypatch):
    import json
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_app import Client, make_app
    monkeypatch.setattr(outlook, "available", lambda: True)
    monkeypatch.setattr(outlook, "STATE", str(tmp_path / "state.json"))
    monkeypatch.setattr(outlook, "last_result", lambda path=None: None)
    app, root = make_app(tmp_path)
    c = Client(app)
    assert 'name="outlook_calendar"' in c.text("/settings")
    r = c.post("/outlook/sync")
    assert "/settings" in r.headers["Location"]  # no calendar chosen yet
    monkeypatch.setattr(outlook, "sync_soon", lambda store, cal: None)
    c.post("/settings", {"name": "Alice", "roots": str(root), "outlook_calendar": "SR&ED time"})
    settings = json.loads((tmp_path / "settings-Alice.json").read_text())
    assert settings["outlook_calendar"] == "SR&ED time"
    c.new_project("Ketamine")
    page = c.text("/")
    assert "Sync with Outlook now" in page and "SR&amp;ED time" in page
