"""Automatic (email) time entries never overlap the time you recorded: they're folded into it."""
from datetime import date, datetime

from research_tracker import activity, outlookmail, overlap
from research_tracker.store import Store


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("Maureen", "", "active", "")
    return store, store.project(key)


def email(store, proj, day, start, end, subject, topic="Methods"):
    store.log(proj, f"Email: {subject}\nWith: Maureen\nTopic: {topic} (suggested from the email; check the activity)",
              kind="work", auto=False, when=day, hours=0.25, start=start, end=end, source="email", activity="Study Design")


def work(store, proj):
    return sorted(((t["start"], t["end"], t["source"], t["text"]) for t in store.items(proj, "timeline") if t["kind"] == "work"))


def test_email_folded_into_your_entry(tmp_path):
    store, proj = setup(tmp_path)
    store.log(proj, "Drafted protocol", kind="work", auto=False, when="2026-12-01", hours=2, start="09:00", end="11:00",
              activity="Study Design", source="timer")
    email(store, proj, "2026-12-01", "10:05", "10:20", "Inclusion criteria")
    email(store, proj, "2026-12-01", "10:55", "11:10", "RE: Inclusion criteria")  # partly overlapping
    email(store, proj, "2026-12-01", "14:00", "14:15", "Budget", "Ethics and admin")  # on its own: stays
    assert overlap.reconcile(store, proj, now=datetime(2026, 12, 1, 15, 0)) == 2
    w = work(store, proj)
    assert [(a, b, s) for a, b, s, _ in w] == [("09:00", "11:00", "timer"), ("14:00", "14:15", "email")]
    timer = [t for t in store.items(proj, "timeline") if t.get("source") == "timer"][0]
    assert timer["text"] == ("Drafted protocol\n- Email 10:05: Inclusion criteria (with Maureen; topic Methods)\n"
                             "- Email 10:55: RE: Inclusion criteria (with Maureen; topic Methods)")
    assert timer["hours"] == 2 and timer["start"] == "09:00"  # your times are never changed
    assert timer["history"].count("by Research Tracker: added Email") == 2
    assert overlap.reconcile(store, proj) == 0  # nothing left to do


def test_overlapping_emails_merge(tmp_path):
    store, proj = setup(tmp_path)
    email(store, proj, "2026-12-01", "09:00", "09:15", "Protocol")
    email(store, proj, "2026-12-01", "09:10", "09:25", "Data access")
    email(store, proj, "2026-12-02", "09:10", "09:25", "Other day")
    assert overlap.reconcile(store, proj) == 1
    w = work(store, proj)
    assert [(a, b) for a, b, _, _ in w] == [("09:00", "09:25"), ("09:10", "09:25")]
    merged = [t for t in store.items(proj, "timeline") if t["date"] == "2026-12-01" and t["kind"] == "work"][0]
    assert merged["hours"] == 0.42 and "- Email 09:10: Data access" in merged["text"] and not merged["history"]


def test_edited_email_entry_is_yours(tmp_path):
    store, proj = setup(tmp_path)
    email(store, proj, "2026-12-01", "09:00", "09:15", "Protocol")
    entry = [t for t in store.items(proj, "timeline") if t["kind"] == "work"][0]
    store.amend_time_entry(proj, entry, {"end": "10:00", "hours": 1.0})
    email(store, proj, "2026-12-01", "09:30", "09:45", "RE: Protocol")
    overlap.reconcile(store, proj)
    w = work(store, proj)
    assert len(w) == 1 and w[0][:2] == ("09:00", "10:00") and "- Email 09:30: RE: Protocol" in w[0][3]


def test_new_email_entries_folded_at_once(tmp_path):
    from research_tracker import mailimport
    store, proj = setup(tmp_path)
    store.log(proj, "Analysis", kind="work", auto=False, when="2026-12-01", hours=3, start="08:00", end="11:00",
              activity="Data Analysis")
    m = mailimport._record("<a@x>", datetime(2026, 12, 1, 9, 30), "Cox results", [("Joe", "j@x")], [], [])
    assert outlookmail.log_entries(store, proj, {"cox": [m]}, datetime.now()) == 1
    w = work(store, proj)
    assert len(w) == 1 and "Email 09:30: Cox results" in w[0][3]


def test_email_entry_doesnt_hide_document_work(tmp_path):
    store, proj = setup(tmp_path)
    email(store, proj, "2026-12-01", "10:00", "10:15", "Hi")
    session = {"id": "s", "date": "2026-12-01", "start": "2026-12-01T09:00:00", "end": "2026-12-01T12:00:00",
               "files": [], "commits": []}
    assert not activity.covered(session, store.items(proj, "timeline"))
