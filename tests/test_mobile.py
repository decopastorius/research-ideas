"""Phone app tests: schema stays in sync, and an end-to-end run against a simulated Dropbox
whose results are read back with the desktop app's own storage code."""
import os
import shutil
import subprocess

import pytest

from research_tracker import schema
from research_tracker.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_schema_js_up_to_date():
    with open(schema.OUT, encoding="utf-8") as f:
        assert f.read() == schema.render(), "Run: python -m research_tracker.schema"


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_phone_app_files_parse():
    """A syntax error in any phone file leaves the app stuck on 'Loading…'."""
    for name in sorted(os.listdir(os.path.join(ROOT, "mobile"))):
        if name.endswith(".js"):
            with open(os.path.join(ROOT, "mobile", name), encoding="utf-8") as f:
                r = subprocess.run(["node", "--input-type=module", "--check"], stdin=f, capture_output=True, text=True)
            assert r.returncode == 0, f"{name}: {r.stderr}"


def node_playwright_available():
    if not shutil.which("node"):
        return False
    return subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode == 0


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


@pytest.mark.skipif(not node_playwright_available(), reason="needs node + playwright")
def test_mobile_end_to_end(tmp_path):
    dbx = tmp_path / "dropbox"
    root = dbx / "Research Projects"
    root.mkdir(parents=True)
    store = Store([str(root)], "Desktop User")
    key = store.create_project("Statin use and dementia risk", "Cohort study.", "active", "pharmacoepi")
    proj = store.project(key)
    store.save_item(proj, "hypotheses", {"statement": "Statins lower dementia risk", "status": "open"})
    store.save_item(proj, "actions", {"text": "Renew REB approval", "kind": "task", "due_date": "2026-12-10", "done": False})
    write(str(root / key / "papers" / "20261101-090000-aaaa-statins-review.md"),
          "---\nid: 20261101-090000-aaaa\ncreated: 2026-11-01T09:00:00\ntitle: Statins review\n"
          "status: read\nrelevance: high\n---\n")
    write(str(root / "Inbox" / "Text file.txt"), "paper: 10.1001/jamaneurol.2022.0123\nRecommended by Maria\n")
    write(str(root / "Inbox" / "_How to add notes from your phone.txt"), "help")
    write(str(root / key / "Correspondence" / "Statins.mbox"), "From x\n")
    # File activity recorded by the desktop app: one session during work logged on the phone today (09:00-11:30),
    # and two earlier sessions with no time entry.
    from datetime import date as _d, timedelta as _t
    from research_tracker import activity
    today, yday, before = _d.today(), _d.today() - _t(days=1), _d.today() - _t(days=2)
    activity.append_events(store.project(key), [
        {"t": f"{today}T09:20:00", "kind": "file", "path": "code/a.R"},
        {"t": f"{today}T10:05:00", "kind": "commit", "repo": "code", "hash": "abc123", "msg": "Sensitivity runs"},
        {"t": f"{yday}T14:02:00", "kind": "file", "path": "manuscript/draft.docx"},
        {"t": f"{yday}T15:00:00", "kind": "file", "path": "manuscript/draft.docx"},
        {"t": f"{before}T08:10:00", "kind": "file", "path": "notes.txt"},
    ])
    activity.write_sessions(store.project(key))
    # Existing projects in the user's own structure, from before the app.
    write(str(dbx / "Projetos" / "Current" / "Old cohort study" / "data.csv"), "a,b\n")
    for i in range(30):  # a deep folder of the user's own data: must not be listed
        write(str(dbx / "Projetos" / "Current" / "Old cohort study" / "raw-data" / f"y{i}" / "part.csv"), "x")
    write(str(dbx / "Projetos" / "Current" / "Old cohort study" / "Papers" / "reading notes.md"), "My own notes")
    os.makedirs(dbx / "Projetos" / "Finished" / "Thesis chapter 2")

    # The project template (made by the desktop app), with a file the phone must copy as is.
    from research_tracker import template
    template.ensure(store)
    write(str(root / template.FOLDER / "08_admin" / "budget.xlsx"), "binary-ish")

    shots = os.environ.get("MOBILE_SCREENSHOTS") or str(tmp_path / "shots")
    os.makedirs(shots, exist_ok=True)
    r = subprocess.run(["node", os.path.join(ROOT, "tests", "mobile_e2e.js"), os.path.join(ROOT, "mobile"), str(dbx), shots],
                       capture_output=True, text=True, timeout=180)
    print(r.stdout)
    assert r.returncode == 0, r.stdout + r.stderr

    # The desktop app reads everything the phone wrote.
    store = Store([str(root)], "Desktop User")
    proj = store.project(key)
    actions = store.items(proj, "actions")
    assert {a["text"]: a["done"] for a in actions} == {"Renew REB approval": True, "email Maria about the lag": False}
    assert [a["kind"] for a in actions if a["text"].startswith("email")] == ["task"]
    disc = store.items(proj, "discussions")[0]
    assert disc["topic"] == "Coffee with Maria" and disc["summary"] == "She suggests a 1-year lag." and disc["date"]
    assert store.items(proj, "hypotheses")[0]["status"] == "supported"
    papers = {p["title"]: p for p in store.items(proj, "papers")}
    assert papers["Statins and cognitive decline"]["doi"] == "10.1001/jamaneurol.2022.0123"
    assert papers["Statins review"]["relevance"] == "low"
    assert any("phone conflicted copy" in c for c in store.conflicts(proj))
    log = store.items(proj, "timeline")
    work = [t for t in log if not t["auto"]]
    assert any(t["text"] == "drafted methods section" and t["by"] == "Phone User" for t in work)
    assert any(t["kind"] == "milestone" and "supported" in t["text"] for t in log)
    new = store.project("deprescribing-and-falls")
    assert new and new["summary"] == "Use long-term care data." and new["status"] == "seed"
    # The phone copied the project template into the new project, with placeholders filled.
    newdir = root / "deprescribing-and-falls"
    readme = (newdir / "README.md").read_text()
    assert readme.startswith("# Deprescribing and falls") and "{{" not in readme and "~/Code/deprescribing-and-falls" in readme
    assert (newdir / "07_SRED_documentation" / "records" / "lab_notebook" / "_TEMPLATE.md").exists()
    assert (newdir / "08_admin" / "ethics").is_dir() and (newdir / "08_admin" / "budget.xlsx").read_text() == "binary-ish"
    assert not (newdir / template.ABOUT).exists() and not list(newdir.rglob(".keep"))
    assert (newdir / "04_code.link").read_text().strip() == "~/Code/deprescribing-and-falls"
    assert os.path.getmtime(newdir / "CLAUDE.md") < 1e9  # keeps the template's date: not shown as new work
    assert template.missing(store, new) == []
    assert template.resolve_links(new) == ["04_code"] and os.path.islink(newdir / "04_code")
    assert not (newdir / "04_code.link").exists()
    assert not (root / "Inbox" / "Text file.txt").exists()
    assert (root / "Inbox" / "_How to add notes from your phone.txt").exists()
    # SR&ED fields and time entries written by the phone, read by the desktop code
    proj = store.project(key)
    assert proj["sred"] and proj["uncertainty"].startswith("Whether target trial emulation")
    from research_tracker import sred
    work = {w["text"]: w for w in sred.work_entries(store.items(proj, "timeline"))}
    timed = work["Ran sensitivity analysis"]
    assert (timed["activity"], timed["start"], timed["end"], timed["hours"]) == ("Testing", "09:00", "12:00", 3.0)
    assert "activity: Data Analysis → Testing" in timed["history"] and "end: 11:30 → 12:00" in timed["history"]
    timer = work["Protocol revisions"]
    assert timer["activity"] == "Study Design" and timer["source"] == "timer" and 1.45 <= timer["hours"] <= 1.55
    assert work["Department meeting"]["activity"] == "Non-SR&ED"
    assert work["Reading papers"]["activity"] == "" and work["Reading papers"]["source"] == "timer"  # decided later
    assert work["Desktop session"]["activity"] == "Testing" and work["Desktop session"]["source"] == "timer"
    # The phone's calendar file is exactly what the desktop app would write (so they never fight over it).
    from research_tracker import timecal
    phone_feed = (root / "_Time tracking.ics").read_bytes().decode("utf-8")
    assert phone_feed == timecal.calendar(timecal.entries(store))
    logged = [w for w in work.values() if w["source"] == "activity"]
    assert len(logged) == 1 and logged[0]["activity"] == "Conclusions" and logged[0]["start"] == "14:00" and logged[0]["end"] == "15:00"
    assert len(os.listdir(root / key / "activity" / "dismissed")) == 1
    written = sred.generate(store, proj)
    assert any("271 Time sheet" in w for w in written)

    old = Store([str(dbx / "Projetos" / "Current"), str(dbx / "Projetos" / "Finished")])
    adopted = {p["title"]: p["status"] for p in old.projects()}
    assert adopted == {"Old cohort study": "active", "Thesis chapter 2": "published"}
    assert old.items(old.project("Old cohort study"), "papers") == []


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_time_calendar_identical_in_both_apps(tmp_path):
    """Both apps write _Time tracking.ics; identical output means they never fight over it."""
    import json as _json
    from research_tracker import timecal
    entries = [
        ({"id": "20261110-130500-ab12", "created": "2026-11-10T13:05:00", "date": "2026-11-10", "start": "13:00",
          "end": "16:30", "hours": 3.5, "activity": "Data Analysis", "source": "timer",
          "text": "Ran Cox model; checked PH, residuals, and influence — ok"}, "Statin use & dementia"),
        ({"id": "20261111-090000-cd34", "created": "2026-11-11T18:00:00", "date": "2026-11-11", "start": "",
          "end": "", "hours": 1.25, "activity": "", "source": "manual",
          "text": "Leitura de artigos sobre viés de tempo imortal\nsegunda linha " + "é" * 60}, "Projeto São Paulo"),
        ({"id": "20261112-080000-ef56", "created": "2026-11-12T08:00:00", "date": "2026-11-12", "start": "23:30",
          "end": "", "hours": 1.5, "activity": "Statistical/Mathematical Modeling", "source": "manual",
          "text": "Late session crossing midnight"}, "P"),
    ]
    entries.append(({"id": "20261128-131521-de73", "created": "2026-11-28T13:15:21", "date": "2026-11-28", "start": "13:15",
                     "end": "13:15", "hours": 0.02, "activity": "Study Design", "source": "timer", "text": "Study Design (timer)"},
                    "ketamine safety and effectiveness"))
    import time as _time
    old_tz = os.environ.get("TZ")
    os.environ["TZ"] = "America/Toronto"
    _time.tzset()
    try:
        py = timecal.calendar(list(reversed(entries)))
    finally:
        if old_tz is None:
            os.environ.pop("TZ")
        else:
            os.environ["TZ"] = old_tz
        _time.tzset()
    script = tmp_path / "run.mjs"
    script.write_text(
        f"import {{ calendar }} from {_json.dumps('file://' + os.path.join(ROOT, 'mobile', 'timecal.js'))};\n"
        "let data = ''; process.stdin.on('data', (c) => data += c);\n"
        "process.stdin.on('end', () => process.stdout.write(calendar(JSON.parse(data))));\n")
    js = subprocess.run(["node", str(script)], input=_json.dumps([[e, t] for e, t in entries]).encode(),
                        capture_output=True, check=True, env={**os.environ, "TZ": "America/Toronto"}).stdout.decode("utf-8")  # bytes: keep \r\n as written
    assert js == py
    assert "DTSTART;VALUE=DATE:20261111\r\nDTEND;VALUE=DATE:20261112" in py
    assert "DTSTART:20261113T043000Z\r\nDTEND:20261113T060000Z" in py  # 23:30 Toronto + 1.5 h, in UTC
    assert "DTSTAMP:20261128T181521Z\r\nDTSTART:20261128T181500Z\r\nDTEND:20261128T181600Z" in py  # 1-minute timer
    assert "METHOD:PUBLISH" in py and "X-PUBLISHED-TTL:PT1H" in py
    assert all(len(line.encode()) <= 75 for line in py.split("\r\n"))
    assert "SUMMARY:Statin use & dementia: Data Analysis (3.5 h)" in py
    assert r"Ran Cox model\; checked PH\, residuals" in py.replace("\r\n ", "")
