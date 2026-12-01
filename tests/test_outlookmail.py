"""Emails filed in Outlook project folders become time entries; opening Office documents counts as activity."""
import os
import time
from datetime import datetime

from research_tracker import activity, mailimport, outlookmail
from research_tracker.store import Store

RS, US, GS = "\x1e", "\x1f", "\x1d"


class FakeOutlook:
    """Folders: {name: [message ids]}; folder ids are "F" + a number."""

    def __init__(self, folders, messages):
        self.folders = {f"F{i}": (name, ids) for i, (name, ids) in enumerate(folders.items())}
        self.messages, self.created, self.asked, self.paths = messages, [], [], []

    def ids(self, name):
        return next(i for i, (n, _) in self.folders.items() if n == name)

    def __call__(self, script, argv):
        self.paths.append(argv[0])
        if script is outlookmail.LIST_SCRIPT:
            return "".join(US.join([name, fid] + ids) + RS for fid, (name, ids) in self.folders.items())
        if script is outlookmail.CREATE_SCRIPT:
            out = ""
            for name in argv[1:]:
                fid = f"F{len(self.folders)}"
                self.folders[fid] = (name, [])
                self.created.append(name)
                out += fid + RS
            return out + "ERR:"
        self.asked.append(list(argv))
        return "".join(US.join([i] + self.messages[i]) + RS for i in argv)


def msg(sent, sender, to, subject, mid):
    return [sent, sent, sender, GS.join(to) + GS, "", subject, mid]


def test_filed_emails_become_time_entries(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Ketamine safety", "", "active", "")
    store.create_project("Old study", "", "published", "")
    proj = store.project(key)
    # Your own folders, one with the project's name and emails in it: never read.
    fake = FakeOutlook({"Ketamine safety": ["98"], "Unrelated": ["99"]}, {})
    state = str(tmp_path / "mail.json")
    r = outlookmail.scan(store, "Inbox/1 Projects/", state, fake, now=datetime(2026, 12, 1, 11, 0))
    assert r["error"] == "" and r["emails"] == 0 and fake.asked == []
    assert fake.created == ["Ketamine safety (log time)"]  # published projects get none
    assert fake.paths[0] == "Inbox/1 Projects"  # trailing slash ignored
    # Filing emails into the app's folder.
    mine = fake.ids("Ketamine safety (log time)")
    fake.folders[mine][1].extend(["11", "12", "13"])
    fake.messages.update({
        "11": msg("2026-12-1 9:5:0", "Maria Silva <maria@x.org>", ["Me <me@sb.ca>"], "Liver labs in CLIF", "<a@x>"),
        "12": msg("2026-12-1 9:40:0", "Me <me@sb.ca>", ["Maria Silva <maria@x.org>"], "RE: Liver labs in CLIF", "<b@x>"),
        "13": msg("2026-12-1 10:0:0", "Joe <joe@x.org>", ["Me <me@sb.ca>"], "REB amendment", "<c@x>"),
    })
    r = outlookmail.scan(store, "Inbox/1 Projects", state, fake, now=datetime(2026, 12, 1, 11, 30))
    assert r == {"at": "2026-12-01T11:30:00", "emails": 3, "entries": 3, "error": ""}
    assert fake.asked == [["11", "12", "13"]] and len(fake.created) == 1
    work = sorted((t["date"], t["start"], t["end"], t["hours"], t["source"], t["activity"], t["text"].split("\n")[0])
                  for t in store.items(proj, "timeline") if t["kind"] == "work")
    assert work == [  # at the time each was received or sent, not when filed (11:30)
        ("2026-12-01", "09:05", "09:20", 0.25, "email", "Data Collection", "Email: Liver labs in CLIF"),
        ("2026-12-01", "09:40", "09:55", 0.25, "email", "Data Collection", "Email: Liver labs in CLIF"),
        ("2026-12-01", "10:00", "10:15", 0.25, "email", "Non-SR&ED", "Email: REB amendment")]
    topics = {d["topic"] for d in store.items(proj, "discussions")}
    assert topics == {"Email: Liver labs in CLIF", "Email: REB amendment"}
    assert mailimport.known_ids(proj) == {"<a@x>", "<b@x>", "<c@x>"}

    # Nothing new: no entries, and Outlook isn't asked for details again.
    r = outlookmail.scan(store, "Inbox/1 Projects", state, fake, now=datetime(2026, 12, 1, 12, 0))
    assert r["emails"] == 0 and len(fake.asked) == 1
    # A new reply filed later joins its conversation and gets its own entry.
    fake.folders[mine][1].append("14")
    fake.messages["14"] = msg("2026-12-2 8:0:0", "Maria Silva <maria@x.org>", ["Me <me@sb.ca>"], "RE: Liver labs in CLIF", "<d@x>")
    r = outlookmail.scan(store, "Inbox/1 Projects", state, fake, now=datetime(2026, 12, 2, 8, 10))
    assert (r["emails"], r["entries"]) == (1, 1)
    assert len(store.items(proj, "discussions")) == 2
    # Renaming the folder in Outlook keeps it working (it's known by its id).
    fake.folders[mine] = ("Ketamine (emails to log)", fake.folders[mine][1])
    outlookmail.scan(store, "Inbox/1 Projects", state, fake)
    assert len(fake.created) == 1
    # The same email also exported to Correspondence isn't recorded twice.
    assert mailimport.record_messages(store, proj, [mailimport._record("<d@x>", None, "RE: Liver labs in CLIF", [], [], [])]) == {}


def test_project_folders_created_and_errors_reported(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    store.create_project("New idea: A/B", "", "seed", "")
    store.create_project("Parked one", "", "parked", "")
    fake = FakeOutlook({}, {})
    r = outlookmail.scan(store, "Research Tracker", str(tmp_path / "m.json"), fake)
    assert fake.created == ["New idea- A-B"] and r["error"] == ""
    missing = lambda script, argv: "NOFOLDER"
    r = outlookmail.scan(store, "Research Tracker", str(tmp_path / "m.json"), missing)
    assert 'no mail folder "Research Tracker"' in r["error"]
    assert outlookmail.last_result(str(tmp_path / "m.json"))["error"] == r["error"]
    assert outlookmail.scan(store, "", str(tmp_path / "m.json"), fake) is None


def test_parse_details():
    out = US.join(["7", "2026-12-1 9:5:7", "", "Maria <MARIA@x.org>", "A <a@x>" + GS + "<b@x>" + GS, "", "Hi, there", " <id@x>"]) + RS
    m = outlookmail.parse_details(out)["7"]
    assert m["when"] == datetime(2026, 12, 1, 9, 5, 7) and m["id"] == "<id@x>" and m["subject"] == "Hi, there"
    assert m["from"] == [("Maria", "maria@x.org")] and m["to"] == [("A", "a@x"), ("", "b@x")]


def test_opening_office_documents_counts_as_activity(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("P")
    proj = store.project(key)
    d = root / key / "manuscript"
    d.mkdir()
    (d / "Draft methods.docx").write_text("x")
    (d / "Data.xlsx").write_text("x")
    old = time.time() - 30 * 86400
    for f in d.iterdir():
        os.utime(f, (old, old))
    w = activity.Watcher(str(tmp_path / "s.json"))
    assert w.scan_project(proj) == 0
    (d / "~$aft methods.docx").write_text("lock")  # Word, long name
    (d / "~$Data.xlsx").write_text("lock")  # Excel
    assert w.scan_project(proj) == 2
    events = [e for e in activity.read_events(proj, "2000-01-01") if e.get("opened")]
    assert sorted(e["path"] for e in events) == ["manuscript/Data.xlsx", "manuscript/Draft methods.docx"]
    assert w.scan_project(proj) == 0  # still open: counted once
    os.remove(d / "~$Data.xlsx")
    assert w.scan_project(proj) == 0
    assert activity.office_document("~$Data.xlsx", ["Data.xlsx"]) == "Data.xlsx"
    assert activity.office_document("~$nknown.docx", ["Other.docx"]) is None

