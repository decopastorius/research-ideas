"""Gmail and Google Calendar through the user's own Google script (with a fake script here)."""
import json
import os
import shutil
import subprocess
import time
from datetime import date, datetime

import pytest

from research_tracker import google, mailimport
from research_tracker.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeScript:
    def __init__(self, messages):
        self.messages, self.calls, self.calendar = messages, [], None

    def __call__(self, url, key, action, params=None, body=None, timeout=120):
        assert key == "K"
        self.calls.append((action, params))
        if action == "mail":
            wanted = params["projects"].split(",")
            return {"address": "andre@gmail.com", "messages": [m for m in self.messages if m["project"] in wanted]}
        if action == "calendar":
            self.calendar = body
            return {"ok": True, "created": len(body["events"]), "deleted": 0}
        raise AssertionError(action)


def test_forwarded_emails_and_calendar(tmp_path, toronto):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Ketamine safety", "", "active", "")
    store.create_project("Old", "", "published", "")
    proj = store.project(key)
    store.log(proj, "Study design", kind="work", auto=False, when=(date.today() - __import__("datetime").timedelta(days=1)).isoformat(), hours=1.5,
              start="13:00", end="14:30", activity="Study Design")
    fwd = datetime.now().replace(microsecond=0)
    utc = fwd.astimezone().astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    fake = FakeScript([
        {"id": "g1", "project": key, "forwarded_at": utc, "message_id": "<a@x>", "subject": "Liver labs",
         "from": "Maria Silva <maria@x.org>", "to": "Andre Amaral <andre@sb.ca>; Joe <joe@x.org>", "cc": "",
         "date": "Monday, December 1, 2026 9:05 AM"},
        {"id": "g2", "project": key, "forwarded_at": utc, "message_id": "<b@x>", "subject": "Budget",
         "from": "Andre Amaral <andre@sb.ca>", "to": "Maria Silva <maria@x.org>", "cc": "", "date": ""},
        {"id": "g3", "project": "old", "forwarded_at": utc, "message_id": "<c@x>", "subject": "x", "from": "", "to": "", "cc": "", "date": ""},
    ])
    state = str(tmp_path / "g.json")
    r = google.sync(store, "https://script.google.com/macros/s/X/exec", "K", state, call=fake)
    assert (r["emails"], r["entries"], r["error"]) == (2, 2, "")
    assert fake.calls[0] == ("mail", {"projects": key})  # only current projects
    work = {t["date"] + " " + t["start"]: t for t in store.items(proj, "timeline") if t.get("source") == "email"}
    first = work["2026-12-01 09:05"]  # the original email's own time
    assert first["text"].startswith("Email: Liver labs\nWith: Maria Silva") and first["end"] == "09:20"
    undated = work[f"{fwd:%Y-%m-%d %H:%M}"]  # no date in the forwarded header: when it was forwarded
    assert undated["text"].startswith("Email: Budget") and undated["hours"] == 0.25
    disc = next(d for d in store.items(proj, "discussions") if d["topic"] == "Email: Liver labs")
    assert "2026-12-01 09:05 · From: Maria Silva" in disc["summary"]
    assert mailimport.known_ids(proj) == {"<a@x>", "<b@x>"}
    assert google.address_for(google.load_state(state), proj) == f"andre+{key}@gmail.com"
    # The calendar gets every time entry, in UTC.
    events = {e["title"]: e for e in fake.calendar["events"]}
    assert fake.calendar["name"] == "SR&ED time"
    study = events["Ketamine safety: Study Design (1.5 h)"]
    assert study["start"].endswith("T18:00:00Z") and study["end"].endswith("T19:30:00Z") and not study["all_day"]
    assert any(t.startswith("Ketamine safety: ") and t.endswith("(0.25 h)") for t in events)
    # Next time: nothing new, calendar unchanged -> not sent again.
    n = len(fake.calls)
    r = google.sync(store, "https://script.google.com/macros/s/X/exec", "K", state, call=fake)
    assert (r["emails"], r["entries"]) == (0, 0) and [c[0] for c in fake.calls[n:]] == ["mail"]
    # A script problem is shown, not raised.
    def broken(*a, **k):
        raise google.GoogleError("Google script: wrong key")
    r = google.sync(store, "https://script.google.com/macros/s/X/exec", "K", state, call=broken)
    assert "wrong key" in r["error"] and google.last_result(state)["error"] == r["error"]


def test_script_has_key_filled_in():
    text = google.script_text("abc123")
    assert 'const KEY = "abc123";' in text and "PASTE-KEY-HERE" not in text.split("const KEY")[1].split("\n")[0]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_script_reads_only_forwarded_header():
    body = ("Thanks, see below.\n\n________________________________\nFrom: Maria Silva <maria@x.org>\n"
            "Sent: Monday, December 1, 2026 9:05 AM\nTo: Andre Amaral <andre@sb.ca>\nCc: Joe <joe@x.org>\n"
            "Subject: Liver labs in CLIF\n\nHi Andre, the ALP values look odd...\nFrom: someone else\n")
    js = ("const s = require(process.argv[1]);\n"
          "console.log(JSON.stringify([s.forwardedHeader(process.argv[2]), s.stripForward('FW: Fwd: Liver labs'),"
          " s.plus('andre@gmail.com', 'ketamine-safety')]));")
    r = subprocess.run(["node", "-e", js, os.path.join(ROOT, "google", "ResearchTracker.gs"), body],
                       capture_output=True, text=True, check=True)
    header, subject, address = json.loads(r.stdout)
    assert header == {"from": "Maria Silva <maria@x.org>", "date": "Monday, December 1, 2026 9:05 AM",
                      "to": "Andre Amaral <andre@sb.ca>", "cc": "Joe <joe@x.org>", "subject": "Liver labs in CLIF"}
    assert subject == "Liver labs" and address == "andre+ketamine-safety@gmail.com"


def test_setup_page(tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    monkeypatch.setattr(google, "STATE", str(tmp_path / "g.json"))
    app, root = make_app(tmp_path)
    c = Client(app)
    import html
    page = html.unescape(c.text("/google/setup"))
    settings = json.loads((tmp_path / "settings-Alice.json").read_text())
    assert settings["google_key"] and f'const KEY = "{settings["google_key"]}";' in page
    r = c.post("/google/setup", {"google_url": "https://example.com/x"})
    assert json.loads((tmp_path / "settings-Alice.json").read_text())["google_url"] == ""
    monkeypatch.setattr(google, "_call", lambda url, key, action, **kw: {"ok": True, "address": "andre@gmail.com"})
    monkeypatch.setattr(google, "sync_soon", lambda *a: None)
    c.post("/google/setup", {"google_url": "https://script.google.com/macros/s/X/exec"})
    s = json.loads((tmp_path / "settings-Alice.json").read_text())
    assert s["google_url"].endswith("/exec") and s["google_key"] == settings["google_key"]
    # Saving the main settings keeps the Google connection.
    c.post("/settings", {"name": "Alice", "roots": str(root)})
    assert json.loads((tmp_path / "settings-Alice.json").read_text())["google_key"] == settings["google_key"]
    c.new_project("Ketamine")
    assert "Sync with Google now" in c.text("/")

