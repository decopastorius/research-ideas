"""Emails logged by a Power Automate flow: small text files in the project's Log email folder."""
import os
import time
from datetime import datetime

from research_tracker import activity, maildrop, mailimport
from research_tracker.store import Store

FILE = """subject: RE: Liver labs in CLIF
from: maria@x.org
to: andre@sb.ca;joe@x.org
cc:
received: 2026-12-01T14:05:00+00:00
message-id: <abc@x.org>
moved: 2026-12-01T16:30:12.1234567Z"""


def test_flow_files_become_time_entries(tmp_path, toronto):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Ketamine", "", "active", "")
    proj = store.project(key)
    maildrop.scan(store)
    folder = root / key / "Log email"
    assert folder.is_dir()  # ready for the flow
    (folder / "20261201-163012-123.txt").write_text(FILE)
    (folder / "20261201-163013-456.txt").write_text(FILE.replace("<abc@x.org>", "<def@x.org>").replace("RE: ", ""))
    old = time.time() - 60
    for f in folder.iterdir():
        os.utime(f, (old, old))
    assert maildrop.scan(store) == (2, 1)  # two emails of one conversation, moved together: one entry
    assert list(folder.iterdir()) == []  # files removed once read
    work = [t for t in store.items(proj, "timeline") if t.get("source") == "email"]
    # At the time received (14:05 UTC = 09:05 Toronto), not when moved (16:30 UTC)
    assert len(work) == 1 and (work[0]["date"], work[0]["start"], work[0]["end"]) == ("2026-12-01", "09:05", "09:20")
    assert work[0]["text"].startswith("Email: Liver labs in CLIF (2 emails)")
    assert mailimport.known_ids(proj) == {"<abc@x.org>", "<def@x.org>"}
    disc = store.items(proj, "discussions")[0]
    assert "2026-12-01 09:05 · From: maria@x.org · To: andre@sb.ca, joe@x.org" in disc["summary"]
    # The same email moved again isn't logged twice; files still being synced are left for next time.
    (folder / "again.txt").write_text(FILE)
    os.utime(folder / "again.txt", (old, old))
    (folder / "fresh.txt").write_text(FILE.replace("<abc@x.org>", "<new@x.org>"))
    assert maildrop.scan(store) == (0, 0) and os.listdir(folder) == ["fresh.txt"]
    # The folder is the app's: never counted as your work.
    assert not any(p.startswith("Log email") for p in activity.scan_files(proj["path"]))


def test_shared_folder_with_project_line(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Ketamine", "", "active", "")
    shared = tmp_path / "OneDrive" / "Research Tracker emails"
    shared.mkdir(parents=True)
    (shared / "a.txt").write_text(f"project: {key}\n" + FILE)
    (shared / "b.txt").write_text("project: unknown-project\n" + FILE)
    old = time.time() - 60
    for f in shared.iterdir():
        os.utime(f, (old, old))
    assert maildrop.scan(store, str(shared)) == (1, 1)
    assert os.listdir(shared) == ["b.txt"]  # not a project here: left alone


def test_parse_ignores_other_lines():
    d = maildrop.parse("Hello\nsubject: A: B\nSubject: second\nbody: no\n")
    assert d == {"subject": "A: B"}
    assert maildrop._time("2026-12-01T16:30:12.1234567Z") is not None and maildrop._time("") is None


def test_batch_moved_at_once_keeps_each_emails_time(tmp_path, toronto):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Ketamine", "", "active", "")
    folder = root / key / "Log email"
    folder.mkdir()
    days = [("2026-11-20T13:00:00Z", "Protocol", "<1@x>"), ("2026-11-20T13:10:00Z", "RE: Protocol", "<2@x>"),
            ("2026-11-20T15:00:00Z", "RE: Protocol", "<3@x>"), ("2026-11-24T19:30:00Z", "Data access", "<4@x>")]
    for i, (received, subject, mid) in enumerate(days):
        (folder / f"{i}.txt").write_text(f"subject: {subject}\nfrom: a@x\nreceived: {received}\nmessage-id: {mid}\n"
                                         "moved: 2026-12-01T16:30:00Z\n")
    old = time.time() - 60
    for f in folder.iterdir():
        os.utime(f, (old, old))
    assert maildrop.scan(store) == (4, 3)
    work = sorted((t["date"], t["start"], t["end"], t["text"].split("\n")[0])
                  for t in store.items(store.project(key), "timeline") if t.get("source") == "email")
    assert work == [("2026-11-20", "08:00", "08:25", "Email: Protocol (2 emails)"),  # 13:10 within 15 min of 13:00
                    ("2026-11-20", "10:00", "10:15", "Email: Protocol"),
                    ("2026-11-24", "14:30", "14:45", "Email: Data access")]


def test_scheduled_flow_list(tmp_path, toronto):
    """A flow that runs every 15 minutes saves the folder's emails as a CSV table; only new ones are logged."""
    import csv
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Maureen", "", "active", "")
    proj = store.project(key)
    folder = root / key / "Log email"
    folder.mkdir()
    head = ["subject", "from", "to", "cc", "received", "message-id"]

    def write(name, rows):
        with open(folder / name, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(head)
            w.writerows(rows)
        old = time.time() - 60
        os.utime(folder / name, (old, old))

    old_mail = ["Platelet protocol, draft 1", "Maureen <m@x.org>", "andre@sb.ca", "", "2026-06-01T13:00:00Z", "<old@x>"]
    recent = ["TTE data", "Maureen <m@x.org>", "andre@sb.ca;joe@x.org", "", "2026-11-28T15:00:00Z", "<recent@x>"]
    write("20261201-090000.csv", [old_mail, recent])
    now = datetime(2026, 12, 1, 9, 5)
    assert maildrop.scan(store, now=now) == (2, 2)  # every email in the folder gets a time entry, old ones too
    assert os.listdir(folder) == []
    timed = sorted((t["date"], t["start"]) for t in store.items(proj, "timeline") if t.get("source") == "email")
    assert timed == [("2026-06-01", "09:00"), ("2026-11-28", "10:00")]
    assert {d["topic"] for d in store.items(proj, "discussions")} == {"Email: Platelet protocol, draft 1", "Email: TTE data"}
    # Next lists: the same emails again are ignored; an old email moved in now is timed at its received time.
    moved_in = ["Echo reading", "Joe <joe@x.org>", "andre@sb.ca", "", "2026-03-10T14:00:00Z", "<moved@x>"]
    write("20261201-091500.csv", [old_mail, recent, moved_in])
    assert maildrop.scan(store, now=now) == (1, 1)
    write("20261201-093000.csv", [old_mail, recent, moved_in])
    assert maildrop.scan(store, now=now) == (0, 0)
    timed = sorted((t["date"], t["start"]) for t in store.items(proj, "timeline") if t.get("source") == "email")
    assert timed == [("2026-03-10", "10:00"), ("2026-06-01", "09:00"), ("2026-11-28", "10:00")]
    write("20261201-094500.csv", [])  # an empty folder: header only
    assert maildrop.scan(store, now=now) == (0, 0) and os.listdir(folder) == []


def test_emails_listed_before_get_their_entries_once(tmp_path, toronto):
    """Emails recorded earlier without a time entry get one now; ones that have an entry aren't doubled."""
    import csv
    from research_tracker import outlookmail
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Maureen", "", "active", "")
    proj = store.project(key)
    rec = lambda mid, when, subject: mailimport._record(mid, when, subject, [("Maureen", "m@x.org")], [], [])
    a = rec("<a@x>", datetime(2026, 5, 1, 9, 0), "Protocol draft")
    b = rec("<b@x>", datetime(2026, 11, 28, 10, 0), "TTE data")
    new = mailimport.record_messages(store, proj, [a, b])
    outlookmail.log_entries(store, proj, {k: v for k, v in new.items() if v[0]["id"] == "<b@x>"}, datetime.now())
    folder = root / key / "Log email"
    folder.mkdir()
    with open(folder / "list.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["subject", "from", "received", "message-id", "preview"])
        w.writerow(["Protocol draft", "m@x.org", "2026-05-01T13:00:00Z", "<a@x>", "Attached the revised inclusion criteria"])
        w.writerow(["TTE data", "m@x.org", "2026-11-28T15:00:00Z", "<b@x>", ""])
    old = time.time() - 60
    os.utime(folder / "list.csv", (old, old))
    assert maildrop.scan(store) == (0, 1)  # nothing new to the conversations; one missing entry made
    entries = {t["date"]: t for t in store.items(proj, "timeline") if t.get("source") == "email"}
    assert sorted(entries) == ["2026-05-01", "2026-11-28"]
    assert entries["2026-05-01"]["activity"] == "Study Design" and "Topic: Methods" in entries["2026-05-01"]["text"]
    assert "inclusion" not in entries["2026-05-01"]["text"]  # the email's text is never kept
    with open(folder / "list2.csv", "w", newline="") as f:
        f.write("subject,from,received,message-id\nProtocol draft,m@x.org,2026-05-01T13:00:00Z,<a@x>\n")
    os.utime(folder / "list2.csv", (old, old))
    assert maildrop.scan(store) == (0, 0)


def test_topics():
    from research_tracker.emailclass import classify
    assert classify("RE: Manuscript draft for JAMA") == ("Manuscript", "Non-SR&ED")
    assert classify("Cox model results") [1] in ("Data Analysis", "Preliminary Results")
    assert classify("Inclusion criteria for the target trial") == ("Methods", "Study Design")
    assert classify("REB amendment") == ("Ethics and admin", "Non-SR&ED")
    assert classify("Data extraction from CLIF") == ("Data", "Data Collection")
    assert classify("Hello", "Can we meet on Zoom next week?") == ("Meeting", "Study Design")
    assert classify("Hi") == ("Planning/Methods", "Study Design")  # nothing to go on


def test_redo_email_entries(tmp_path, toronto):
    import csv, sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("Maureen", status="active")
    store = Store([str(root)], "Alice")
    proj = store.project(key)
    folder = root / key / "Log email"
    folder.mkdir(exist_ok=True)

    def listing():
        with open(folder / f"{time.time()}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["subject", "from", "received", "message-id", "preview"])
            w.writerow(["Hi", "m@x.org", "2026-05-01T13:00:00Z", "<a@x>", "Revised the inclusion criteria"])
            w.writerow(["Thursday", "m@x.org", "2026-05-02T13:00:00Z", "<b@x>", "Manuscript draft attached"])
        for f in folder.iterdir():
            os.utime(f, (time.time() - 60,) * 2)
        return maildrop.scan(store)

    assert listing() == (2, 2)
    entries = {t["date"]: t for t in store.items(proj, "timeline") if t.get("source") == "email"}
    store.amend_time_entry(proj, entries["2026-05-02"], {"hours": 0.5})  # one you corrected
    r = c.post(f"/p/{key}/emails/redo")
    assert r.status_code == 302
    left = [t for t in store.items(proj, "timeline") if t.get("source") == "email"]
    assert [t["date"] for t in left] == ["2026-05-02"]  # the edited one stays
    assert listing() == (0, 1)  # the next list recreates only the removed one
    entries = {t["date"]: t for t in store.items(proj, "timeline") if t.get("source") == "email"}
    assert sorted(entries) == ["2026-05-01", "2026-05-02"] and entries["2026-05-01"]["activity"] == "Study Design"
