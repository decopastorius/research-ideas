"""The yearly SR&ED claim summary."""
import os
import sys
from datetime import date

from docx import Document

from research_tracker import cra_report
from research_tracker.store import Store


def setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    a = store.project(store.create_project("Ketamine safety", "", "active", ""))
    store.update_project(a, sred=True, objectives="Estimate liver injury risk with ketamine infusions.", started="2025-09-01")
    a = store.project(a["key"])
    store.save_item(a, "hypotheses", {"statement": "Ketamine infusions raise ALP within 7 days", "status": "supported"})
    store.save_item(a, "analyses", {"title": "Cox model of ALP rise", "date": "2026-04-10", "status": "done"})
    b = store.project(store.create_project("Maureen TTE", "", "active", ""))
    store.update_project(b, sred=True, uncertainty="Whether TTE findings change platelet thresholds.")
    b = store.project(b["key"])
    log = lambda p, d, h, act, **kw: store.log(p, "work", kind="work", auto=False, when=d, hours=h, start="09:00",
                                               end="10:00", activity=act, **kw)
    log(a, "2026-01-05", 2, "Study Design")
    log(a, "2026-04-10", 3, "Statistical/Mathematical Modeling")
    log(a, "2026-04-11", 1, "Non-SR&ED")
    log(b, "2026-01-06", 1.5, "Data Collection", activity_by="auto")
    log(b, "2026-01-07", 0.5, "")
    log(b, "2025-12-30", 4, "Data Collection")  # another year
    return store, root, store.project(a["key"]), store.project(b["key"])


def text_of(path):
    doc = Document(path)
    return "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
        " | ".join(c.text for c in r.cells) for t in doc.tables for r in t.rows)


def test_summary(tmp_path):
    store, root, a, b = setup(tmp_path)
    path = cra_report.write(store, [a, b], 2026, "Andre")
    assert path.endswith("SR&ED summaries/SR&ED summary 2026.docx") and os.path.exists(path[:-5] + ".pdf")
    t = text_of(path)
    # The entry with no activity got its most likely one first.
    assert "SR&ED hours: 7" in t and "Other research hours (not SR&ED): 1" in t and "Not classified yet: 0" in t
    assert "Ketamine safety | 5 | 1 | 0 | 6" in t and "Maureen TTE | 2 | 0 | 0 | 2" in t
    assert "Statistical/Mathematical Modeling | 3" in t
    assert "2026-01-05 | 4 | 4" in t  # the week of 5 January
    assert "Line 242: What scientific or technological uncertainties" in t
    assert "Whether TTE findings change platelet thresholds." in t and "Your wording" in t
    assert "It could not be established from existing knowledge or by applying standard methods whether ketamine" in t
    assert "the hypothesis that ketamine infusions raise ALP within 7 days was supported" in t
    assert "From April to June 2026, the work was statistical/mathematical modeling (3 h); it included Cox model" in t
    assert "Drafted by Research Tracker" in t and "Line 202, start date: 2025-09-01" in t
    assert "not yet reviewed" in t and "Filing deadline" not in t and "claimant entity" not in t
    assert "Lines 270 to 282" in t and "hypotheses: 1" in t
    # The drafts were written into the projects' empty fields; your own wording was left alone.
    from research_tracker import sred_drafts
    ka, kb = store.project(a["key"]), store.project(b["key"])
    assert ka["uncertainty"].startswith("The project set out to estimate liver injury") and sred_drafts.is_draft(ka, "uncertainty")
    assert kb["uncertainty"] == "Whether TTE findings change platelet thresholds." and not sred_drafts.is_draft(kb, "uncertainty")


def test_drafts_follow_records_until_you_edit_them(tmp_path):
    from research_tracker import sred_drafts
    store, root, a, b = setup(tmp_path)
    sred_drafts.update(store, a, 2026)
    a = store.project(a["key"])
    assert "was supported" in a["advancements"]
    store.save_item(a, "hypotheses", {"statement": "ALP rise is dose dependent", "status": "refuted"})
    sred_drafts.update(store, store.project(a["key"]), 2026)
    a = store.project(a["key"])
    assert "dose dependent was refuted" in a["advancements"]  # untouched draft: kept up to date
    store.update_project(a, advancements="My own words.")
    store.save_item(store.project(a["key"]), "hypotheses", {"statement": "Something else", "status": "supported"})
    sred_drafts.update(store, store.project(a["key"]), 2026)
    a = store.project(a["key"])
    assert a["advancements"] == "My own words." and not sred_drafts.is_draft(a, "advancements")
    p = store.project(store.create_project("Not SR&ED", "", "active", ""))
    assert sred_drafts.update(store, p) == [] and not store.project(p["key"])["uncertainty"]


def test_page(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("P", sred="1")
    page = c.text("/sred/summary")
    assert "Make the summary" in page and f'value="{key}" checked' in page
    r = c.c.post("/sred/summary", data={"csrf_token": "tok", "year": str(date.today().year), "projects": [key]})
    assert r.status_code == 200 and r.headers["Content-Disposition"].startswith("attachment")
    assert "SR&amp;ED claim summary" in c.text("/settings")
