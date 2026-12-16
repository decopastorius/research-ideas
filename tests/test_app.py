import io
import json
import os
import re

import pytest

from research_tracker import create_app, ris
from research_tracker.store import parse_doc, render_doc
from research_tracker.entities import ENTITIES


def make_app(tmp_path, name="Alice", roots=None, template=False):
    settings = tmp_path / f"settings-{name}.json"
    root = tmp_path / "Dropbox" / "Research Projects"
    root.mkdir(parents=True, exist_ok=True)
    if not template:  # an empty project template: new projects start with nothing extra
        (root / "_Project template").mkdir(exist_ok=True)
    settings.write_text(json.dumps({"name": name, "roots": roots or [str(root)]}))
    return create_app({"TESTING": True, "SETTINGS_PATH": str(settings)}), root


class Client:
    """Wraps the Flask test client, handling the CSRF token automatically."""

    def __init__(self, app):
        self.c = app.test_client()
        with self.c.session_transaction() as s:
            s["csrf_token"] = "tok"

    def get(self, *a, **kw):
        return self.c.get(*a, **kw)

    def text(self, url):
        return self.c.get(url).get_data(as_text=True)

    def post(self, url, data=None, **kw):
        data = dict(data or {})
        data.setdefault("csrf_token", "tok")
        return self.c.post(url, data=data, **kw)

    def new_project(self, title="Idea", **extra):
        r = self.post("/projects/new", {"title": title, **extra})
        return re.search(r"/p/([^/#?]+)", r.headers["Location"]).group(1)


@pytest.fixture
def env(tmp_path):
    app, root = make_app(tmp_path)
    return Client(app), root


def ids(root, key, section):
    folder = root / key / section
    return sorted(p.name[:20] for p in folder.glob("*.md")) if folder.exists() else []


def test_first_run_redirects_to_settings(tmp_path):
    app = create_app({"TESTING": True, "SETTINGS_PATH": str(tmp_path / "none.json")})
    c = Client(app)
    assert "/settings" in c.get("/").headers["Location"]
    target = tmp_path / "Projects"
    r = c.post("/settings", {"name": "Andre", "roots": str(target)})
    assert r.status_code == 302 and target.is_dir()
    assert c.get("/").status_code == 200


def test_csrf_and_host_checks(env):
    c, _ = env
    assert c.c.post("/projects/new", data={"title": "x"}).status_code == 400
    assert c.get("/", headers={"Host": "evil.example"}).status_code == 403


def test_project_folder_and_files(env):
    c, root = env
    key = c.new_project("Statin use & dementia risk", summary="Registry cohort.", tags="pharmacoepi, ageing")
    assert key == "statin-use-dementia-risk"
    text = (root / key / "project.md").read_text()
    assert "title: Statin use & dementia risk" in text and "## Summary\nRegistry cohort." in text
    page = c.text(f"/p/{key}")
    assert "Statin use &amp; dementia risk" in page and "pharmacoepi" in page
    # Same title again gets its own folder.
    assert c.new_project("Statin use & dementia risk") == "statin-use-dementia-risk-2"


def test_sections_round_trip(env):
    c, root = env
    key = c.new_project("Proj")
    c.post(f"/p/{key}/hypotheses/new", {"statement": "Statins lower dementia risk", "rationale": "Line 1\n## not a heading\nLine 3"})
    hid = ids(root, key, "hypotheses")[0]
    c.post(f"/p/{key}/datasets/new", {"name": "CPRD GOLD", "custodian": "MHRA", "access_status": "approved",
                                      "access_expires": "2027-03-31", "variables": "prescriptions, diagnoses"})
    did = ids(root, key, "datasets")[0]
    c.post(f"/p/{key}/analyses/new", {"title": "Cox model, 10y follow-up", "hypothesis_id": hid, "dataset_id": did,
                                      "outcome": "supports", "result": "HR 0.82 (0.75-0.90)"})
    c.post(f"/p/{key}/collaborators/new", {"name": "Dr. Lee"})
    cid = ids(root, key, "collaborators")[0]
    c.post(f"/p/{key}/discussions/new", {"topic": "Kickoff", "date": "2026-11-20", "collaborator_id": cid,
                                         "summary": "Agreed on exposure definition"})
    c.post(f"/p/{key}/actions/new", {"text": "Submit protocol to ISAC", "due_date": "2026-12-01"})
    c.post(f"/p/{key}/opportunities/new", {"name": "Am J Epidemiol", "kind": "journal"})

    page = c.text(f"/p/{key}")
    for s in ["Statins lower dementia risk", "## not a heading", "CPRD GOLD", "Access expires: 2027-03-31",
              "Cox model", "Tests hypothesis: Statins lower", "Dataset: CPRD GOLD", "HR 0.82",
              "With: Dr. Lee", "Submit protocol", "Am J Epidemiol"]:
        assert s in page, s

    # Files are readable Markdown with front matter.
    f = next((root / key / "analyses").glob("*.md")).read_text()
    assert f.startswith("---\nid: ") and "outcome: supports" in f and "## Result\nHR 0.82" in f

    # Status change → milestone on the timeline.
    c.post(f"/p/{key}/hypotheses/{hid}/edit", {"statement": "Statins lower dementia risk", "status": "supported",
                                                "rationale": "Line 1"})
    tl = c.text(f"/p/{key}/timeline")
    assert "Hypothesis marked supported" in tl and "2026-11-20" in tl and "· Alice" in tl

    aid = ids(root, key, "actions")[0]
    c.post(f"/p/{key}/actions/{aid}/toggle")
    assert "Task done: Submit protocol" in c.text(f"/p/{key}/timeline")
    assert "done: yes" in next((root / key / "actions").glob("*.md")).read_text()


def test_hand_edited_file_is_picked_up(env):
    c, root = env
    key = c.new_project("Proj")
    c.post(f"/p/{key}/papers/new", {"title": "Original"})
    path = next((root / key / "papers").glob("*.md"))
    path.write_text(path.read_text().replace("title: Original", "title: Edited in a text editor")
                    + "\n## Notes\nAdded by hand.\n")
    page = c.text(f"/p/{key}")
    assert "Edited in a text editor" in page and "Added by hand." in page


def test_conflicted_copies_flagged_not_loaded(env):
    c, root = env
    key = c.new_project("Proj")
    c.post(f"/p/{key}/papers/new", {"title": "Paper A"})
    path = next((root / key / "papers").glob("*.md"))
    dup = path.with_name(path.stem + " (Bob Smith's conflicted copy 2026-11-27).md")
    dup.write_text(path.read_text().replace("Paper A", "Paper A (Bob's version)"))
    page = c.text(f"/p/{key}")
    assert "conflicting edits" in page and "conflicted copy" in page
    assert "Bob's version" not in page.split("conflicting edits")[1].split("</ul>")[1]


def test_manual_log_and_hours(env):
    c, _ = env
    key = c.new_project()
    c.post(f"/p/{key}/log", {"text": "Cleaned linkage file", "date": "2026-11-01", "hours": "2.5"})
    c.post(f"/p/{key}/log", {"text": "Bad date", "date": "nope"})
    tl = c.text(f"/p/{key}/timeline")
    assert "Cleaned linkage file" in tl and "2.5 hours logged" in tl and "Bad date" not in tl
    assert "Project created" not in c.text(f"/p/{key}/timeline?auto=0")


def test_validation_and_path_safety(env):
    c, _ = env
    key = c.new_project()
    r = c.post(f"/p/{key}/hypotheses/new", {"statement": ""})
    assert r.status_code == 200 and "Statement is required" in r.get_data(as_text=True)
    c.post(f"/p/{key}/papers/new", {"title": "X", "url": "javascript:alert(1)"})
    assert 'href="javascript:' not in c.text(f"/p/{key}")
    assert c.get("/p/..").status_code == 404
    assert c.get(f"/p/{key}/nonsense/new").status_code == 404
    # A ref to an item that doesn't exist is dropped.
    c.post(f"/p/{key}/analyses/new", {"title": "A", "hypothesis_id": "../../etc"})
    assert "Tests hypothesis" not in c.text(f"/p/{key}")


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores file permissions")
def test_read_only_project(env):
    c, root = env
    key = c.new_project("Shared view-only")
    os.chmod(root / key / "project.md", 0o444)
    try:
        page = c.text(f"/p/{key}")
        assert "view-only access" in page
        assert c.post(f"/p/{key}/hypotheses/new", {"statement": "x"}).status_code == 403
    finally:
        os.chmod(root / key / "project.md", 0o644)


def test_two_collaborators_share_a_folder(tmp_path):
    shared = tmp_path / "Dropbox" / "Research Projects"
    alice_app, _ = make_app(tmp_path, "Alice", [str(shared)])
    bob_app, _ = make_app(tmp_path, "Bob", [str(shared)])
    alice, bob = Client(alice_app), Client(bob_app)
    key = alice.new_project("Joint project")
    bob.post(f"/p/{key}/papers/new", {"title": "Bob's paper"})
    page = alice.text(f"/p/{key}")
    assert "Bob&#39;s paper" in page
    assert "· Bob" in alice.text(f"/p/{key}/timeline")


def test_multiple_roots(tmp_path):
    a, b = tmp_path / "Research", tmp_path / "Dropbox"
    for d in (a, b):
        d.mkdir()
    (b / "shared-proj").mkdir()
    (b / "shared-proj" / "project.md").write_text("---\ntitle: Shared with me\nstatus: active\n---\n")
    (b / "Photos").mkdir()  # ordinary folders are ignored
    app, _ = make_app(tmp_path, roots=[str(a), str(b)])
    c = Client(app)
    page = c.text("/")
    assert "Shared with me" in page and "Photos" not in page
    assert c.new_project("Mine") and (a / "mine").is_dir()


def test_dashboard_deadlines_and_actions(env):
    c, root = env
    key = c.new_project("Pipeline idea", status="writing")
    c.post(f"/p/{key}/opportunities/new", {"name": "CIHR Project Grant", "kind": "grant", "deadline": "2099-01-01"})
    from datetime import date, timedelta
    soon = (date.today() + timedelta(days=20)).isoformat()
    c.post(f"/p/{key}/opportunities/new", {"name": "Epidemiology journal", "deadline": soon})
    c.post(f"/p/{key}/datasets/new", {"name": "ICES", "access_status": "approved", "access_expires": soon})
    c.post(f"/p/{key}/actions/new", {"text": "Find a statistician", "kind": "question"})
    page = c.text("/")
    assert "Pipeline idea" in page and "Find a statistician" in page
    assert "Epidemiology journal" in page and "ICES: data access expires" in page
    deadlines = page.split("Upcoming deadlines")[1].split("Next actions")[0]
    assert "CIHR Project Grant" not in deadlines  # beyond 90 days
    c.post(f"/p/{key}/status", {"status": "submitted", "back": "//evil.example/"})
    assert "writing → submitted" in c.text(f"/p/{key}/timeline")


RIS_SAMPLE = """TY  - JOUR\r
AU  - Smith, John\r
AU  - Doe, Jane\r
TI  - Statin use and incident dementia:\r
  a population-based cohort study\r
T2  - American Journal of Epidemiology\r
PY  - 2021//\r
DO  - https://doi.org/10.1093/aje/kwab001\r
UR  - https://example.org/paper\r
N1  - Key reference\r
ER  - \r
\r
TY  - CHAP\r
A1  - Brown, A.\r
T1  - Methods for registry data\r
Y1  - 2019\r
ER  - \r
"""


def test_ris_parse_and_export():
    papers = ris.parse(RIS_SAMPLE)
    assert len(papers) == 2
    p = papers[0]
    assert p["title"] == "Statin use and incident dementia: a population-based cohort study"
    assert p["authors"] == "Smith, John; Doe, Jane" and p["year"] == "2021"
    assert p["doi"] == "10.1093/aje/kwab001" and p["venue"] == "American Journal of Epidemiology"
    out = ris.export(papers)
    assert "AU  - Smith, John\r\nAU  - Doe, Jane" in out and out.count("ER  - ") == 2
    assert ris.parse(out)[0]["title"] == p["title"]


def test_ris_import_and_export_routes(env):
    c, root = env
    key = c.new_project("Refs")
    data = {"file": (io.BytesIO(RIS_SAMPLE.encode("cp1252")), "endnote.txt")}
    r = c.post(f"/p/{key}/papers/import", data, content_type="multipart/form-data", follow_redirects=True)
    assert "Imported 2 papers" in r.get_data(as_text=True)
    data = {"file": (io.BytesIO(RIS_SAMPLE.encode()), "endnote.ris")}
    r = c.post(f"/p/{key}/papers/import", data, content_type="multipart/form-data", follow_redirects=True)
    assert "Imported 0 papers; skipped 2" in r.get_data(as_text=True)
    out = c.text(f"/p/{key}/papers.ris")
    assert "TI  - Methods for registry data" in out


def test_markdown_export(env):
    c, _ = env
    key = c.new_project("Export me")
    c.post(f"/p/{key}/hypotheses/new", {"statement": "Residuals help"})
    md = c.text(f"/p/{key}/export.md")
    assert md.startswith("# Export me") and "## Hypotheses" in md and "Residuals help" in md


def test_doc_format_round_trip():
    ent = ENTITIES["papers"]
    meta = {"id": "x", "title": "T: with colon"}
    text = render_doc(meta, ent.body_fields(), {"notes": "multi\nline"})
    m, s = parse_doc(text, ent.body_fields())
    assert m["title"] == "T: with colon" and s["notes"] == "multi\nline"


# --------------------------------------------------------------------------- phone inbox & summaries

from research_tracker import inbox as inbox_mod


def test_parse_note_prefixes():
    n = inbox_mod.parse_note("todo: email Maria\nabout the protocol")
    assert n["dest"] == "actions" and n["title"] == "email Maria" and n["body"] == "about the protocol"
    n = inbox_mod.parse_note("Q: exclude prevalent MCI?")
    assert n["dest"] == "actions" and n["extra"] == {"kind": "question"}
    n = inbox_mod.parse_note("paper: https://doi.org/10.1093/aje/kwab001.")
    assert n["dest"] == "papers" and n["doi"] == "10.1093/aje/kwab001"
    n = inbox_mod.parse_note("idea:\nFrailty and polypharmacy\nCould use claims data")
    assert n["dest"] == "project" and n["title"] == "Frailty and polypharmacy" and n["body"] == "Could use claims data"
    n = inbox_mod.parse_note("Just a thought", "")
    assert n["dest"] is None and n["title"] == "Just a thought"


def test_inbox_filing_flow(env):
    c, root = env
    key = c.new_project("Statins")
    assert c.text("/").count("note") >= 0  # dashboard creates the inbox
    box = root / "Inbox"
    assert (box / inbox_mod.HELP_FILE).exists()
    (box / "Text file.txt").write_text("met: Call with Maria\nShe suggests a grace period.")
    page = c.text("/")
    assert "1 note from your phone" in page
    inbox_page = c.text("/inbox")
    assert "Call with Maria" in inbox_page and "Discussion" in inbox_page and inbox_mod.HELP_FILE not in inbox_page
    token = re.search(r'name="note" value="([^"]+)"', inbox_page).group(1)

    r = c.post("/inbox/file", {"note": token, "dest": "discussions", "project": key})
    form = c.text(r.headers["Location"])
    assert 'value="Call with Maria"' in form and "She suggests a grace period." in form and "from_inbox" in form

    r = c.post(f"/p/{key}/discussions/new", {"topic": "Call with Maria", "date": "2026-11-28",
                                              "summary": "She suggests a grace period.", "from_inbox": token})
    assert r.headers["Location"].endswith("/inbox")
    assert not (box / "Text file.txt").exists()
    assert "Call with Maria" in c.text(f"/p/{key}")


def test_project_inbox_and_quick_log(env):
    c, root = env
    key = c.new_project("Statins")
    c.get(f"/p/{key}")  # creates the project's Inbox
    (root / key / "Inbox" / "x.txt").write_text("did: re-ran sensitivity analysis")
    token = re.search(r'name="note" value="([^"]+)"', c.text("/inbox")).group(1)
    assert f'value="{key}" selected' in c.text("/inbox")
    c.post("/inbox/file", {"note": token, "dest": "log", "project": key})
    assert "re-ran sensitivity analysis" in c.text(f"/p/{key}/timeline?auto=0")
    assert not (root / key / "Inbox" / "x.txt").exists()


def test_idea_note_becomes_project(env):
    c, root = env
    c.get("/")
    (root / "Inbox" / "idea.md").write_text("idea: Frailty and polypharmacy\nUse drug claims.")
    token = re.search(r'name="note" value="([^"]+)"', c.text("/inbox")).group(1)
    r = c.post("/inbox/file", {"note": token, "dest": "project"})
    assert "Frailty+and+polypharmacy" in r.headers["Location"] or "Frailty%20and" in r.headers["Location"]
    c.post("/projects/new", {"title": "Frailty and polypharmacy", "summary": "Use drug claims.", "from_inbox": token})
    assert (root / "frailty-and-polypharmacy" / "project.md").exists()
    assert not (root / "Inbox" / "idea.md").exists()


def test_inbox_token_cannot_escape(env):
    c, root = env
    c.new_project("P")
    secret = root / "p" / "project.md"
    for token in ["0:p/project.md", "0:../x", "0:Inbox/../p/project.md", "9:Inbox/a.txt", "garbage"]:
        c.post("/inbox/discard", {"note": token})
    assert secret.exists()


def test_phone_readable_summaries(env):
    c, root = env
    key = c.new_project("Statins", summary="Cohort study.")
    c.post(f"/p/{key}/actions/new", {"text": "Renew REB", "due_date": "2026-12-10"})
    c.post(f"/p/{key}/datasets/new", {"name": "ICES", "access_status": "approved", "access_expires": "2027-01-15"})
    overview = (root / key / "_Overview.md").read_text()
    assert overview.startswith("# Statins") and "- [ ] Renew REB (due 2026-12-10)" in overview
    assert "2027-01-15: ICES: data access expires" in overview
    # Overview isn't mistaken for project content, and its conflicted copies are cleaned up.
    (root / key / "_Overview (Bob's conflicted copy 2026-11-28).md").write_text("old")
    page = c.text(f"/p/{key}")
    assert "conflicting edits" not in page
    assert not (root / key / "_Overview (Bob's conflicted copy 2026-11-28).md").exists()
    c.get("/")
    dash = (root / "_Dashboard.md").read_text()
    assert "Renew REB" in dash and "### Active" not in dash and "### Seed" in dash


def test_adopt_existing_folders(tmp_path):
    base = tmp_path / "Dropbox" / "Projetos"
    current, finished = base / "Current", base / "Finished"
    for d in (current / "Old cohort study" / "Papers", finished / "Thesis chapter 2"):
        d.mkdir(parents=True)
    # An old project's own notes file in a folder whose name matches a section: must be ignored.
    (current / "Old cohort study" / "Papers" / "reading notes.md").write_text("My own notes, not front matter")
    (current / "Old cohort study" / "data.csv").write_text("a,b\n")
    app, _ = make_app(tmp_path, roots=[str(current), str(finished)])
    c = Client(app)
    page = c.text("/")
    assert "2 existing folders" in page
    form = c.text("/adopt")
    assert "Old cohort study" in form and "Thesis chapter 2" in form
    assert re.search(r'name="stage-1">.*?<option selected>published', form, re.S)  # Finished → published
    c.post("/adopt", {"f": ["0", "1"], "stage-0": "active", "stage-1": "published"})
    assert (current / "Old cohort study" / "project.md").exists()
    assert (current / "Old cohort study" / "data.csv").read_text() == "a,b\n"
    assert (current / "Old cohort study" / "Papers" / "reading notes.md").exists()
    page = c.text("/p/Old cohort study")
    assert "Old cohort study" in page and "My own notes" not in page
    assert "published" in (finished / "Thesis chapter 2" / "project.md").read_text()
    assert "existing folder" not in c.text("/")


# --------------------------------------------------------------------------- SR&ED

from datetime import date as _date

from research_tracker import sred as sred_mod


def test_sred_project_fields_and_timed_work(env):
    c, root = env
    key = c.new_project("Statins", sred="1", objectives="Estimate the effect.", uncertainty="Can TTE remove bias?")
    text = (root / key / "project.md").read_text()
    assert "sred: yes" in text and "## Technological uncertainty (T661 line 242)\nCan TTE remove bias?" in text
    c.post(f"/p/{key}/log", {"text": "Ran primary model", "date": "2026-11-10", "start": "13:00", "end": "16:30",
                              "activity": "Data Analysis"})
    c.post(f"/p/{key}/log", {"text": "Bad times", "date": "2026-11-10", "start": "16:00", "end": "15:00"})
    c.post(f"/p/{key}/log", {"text": "Invented activity", "date": "2026-11-11", "hours": "1", "activity": "Golf"})
    from research_tracker.store import Store
    s = Store([str(root)])
    work = sred_mod.work_entries(s.items(s.project(key), "timeline"))
    assert [(w["text"], w["hours"], w["activity"], w["start"], w["end"]) for w in work] == [
        ("Ran primary model", 3.5, "Data Analysis", "13:00", "16:30"), ("Invented activity", 1.0, "", "", "")]
    page = c.text(f"/p/{key}")
    assert "SR&amp;ED evidence" in page and "Data Analysis" in page and "<strong>3.5 SR&amp;ED hours</strong>" in page
    assert "1 h in 1 entry without an activity (not counted)" in page


def test_sred_documents_generated_and_versioned(env):
    c, root = env
    key = c.new_project("Statins", sred="1", objectives="Estimate the effect.")
    c.post(f"/p/{key}/hypotheses/new", {"statement": "Statins lower dementia risk"})
    c.post(f"/p/{key}/analyses/new", {"title": "Cox: model", "date": "2026-11-10", "cohort": "Adults 66+",
                                       "outcome": "supports", "result": "HR 0.84"})
    c.post(f"/p/{key}/log", {"text": "Ran model", "date": "2026-11-10", "hours": "2", "activity": "Data Analysis"})
    c.post(f"/p/{key}/sred/generate", {"year": "2026"})
    folder = root / key / "SR&ED" / "2026"
    names = sorted(p.name for p in folder.iterdir())
    for stem in ["271 Time sheet 2026", "273 Project records 2026", "SR&ED evidence index 2026"]:
        assert f"{stem}.docx" in names and f"{stem}.pdf" in names
    assert any(n.startswith("270 Project plan (as of ") and n.endswith(".pdf") for n in names)
    assert any(n.startswith("272 Design - Cox- model (as of ") for n in names)  # ':' made safe for file names
    assert any(n.startswith("277 Results - Cox- model") for n in names)
    assert any(n.startswith("276 Progress report 2026-") for n in names)
    from docx import Document
    ts = Document(str(folder / "271 Time sheet 2026.docx"))
    cells = [c.text for t in ts.tables for r in t.rows for c in r.cells]
    assert "Data Analysis" in cells and "Ran model" in cells
    assert (folder / "271 Time sheet 2026.pdf").read_bytes().startswith(b"%PDF")
    # Nothing changed: nothing rewritten.
    r = c.post(f"/p/{key}/sred/generate", {"year": "2026"}, follow_redirects=True)
    assert "already up to date" in r.get_data(as_text=True)
    # Downloading works, and paths can't escape the SR&ED folder.
    assert c.get(f"/p/{key}/sred/doc?f=2026/271 Time sheet 2026.pdf").status_code == 200
    assert c.get(f"/p/{key}/sred/doc?f=../project.md").status_code == 404


def test_sred_design_snapshot_kept_when_changed(tmp_path):
    from research_tracker.store import Store
    s = Store([str(tmp_path)], "A")
    key = s.create_project("P")
    proj = s.project(key)
    s.update_project(proj, sred=True)
    proj = s.project(key)
    s.save_item(proj, "analyses", {"title": "Model", "date": "2026-03-01", "cohort": "v1", "status": "planned", "outcome": "pending"})
    sred_mod.generate(s, proj, 2026, today=_date(2026, 3, 2))
    a = s.items(proj, "analyses")[0]
    # Simulate an edit on a later day: the earlier design document must survive.
    s.save_item(proj, "analyses", {"cohort": "v2 — revised"}, existing=a)
    path = a["_path"]
    text = open(path).read().replace(f"updated: {s.items(proj, 'analyses')[0]['updated']}", "updated: 2026-04-01T10:00:00")
    open(path, "w").write(text)
    sred_mod.generate(s, proj, 2026, today=_date(2026, 4, 1))
    designs = sorted(p.name for p in (tmp_path / key / "SR&ED" / "2026").glob("272 Design*.docx"))
    assert len(designs) == 2 and any("(as of 2026-04-01)" in d for d in designs)


def test_monthly_report_freezes(tmp_path):
    from research_tracker.store import Store
    s = Store([str(tmp_path)], "A")
    key = s.create_project("P")
    proj = s.project(key)
    s.log(proj, "September work", "work", auto=False, when="2026-09-05", hours=2, activity="Study Design")
    sred_mod.generate(s, proj, 2026, today=_date(2026, 10, 5))  # September still open until Oct 10
    report = tmp_path / key / "SR&ED" / "2026" / "276 Progress report 2026-09.docx"
    first = report.read_bytes()
    s.log(proj, "Late September entry", "work", auto=False, when="2026-09-28", hours=1, activity="Testing")
    sred_mod.generate(s, proj, 2026, today=_date(2026, 10, 8))
    assert report.read_bytes() != first  # still open: updated
    second = report.read_bytes()
    s.log(proj, "Very late entry", "work", auto=False, when="2026-09-29", hours=1)
    sred_mod.generate(s, proj, 2026, today=_date(2026, 10, 20))
    assert report.read_bytes() == second  # closed: frozen
    assert sred_mod.month_frozen("2026-12", _date(2027, 1, 11)) and not sred_mod.month_frozen("2026-12", _date(2027, 1, 10))


def test_sred_file_tagging(env):
    c, root = env
    key = c.new_project("P", sred="1")
    (root / key / "Protocol v2.docx").write_bytes(b"x")
    (root / key / "notes").mkdir()
    (root / key / "notes" / "lab notebook.pdf").write_bytes(b"x")
    page = c.text(f"/p/{key}/sred/files")
    assert "Protocol v2.docx" in page and "notes/lab notebook.pdf" in page and "project.md" not in page
    # Files are listed alphabetically: 0 = notes/lab notebook.pdf, 1 = Protocol v2.docx
    c.post(f"/p/{key}/sred/files", {"1-270": "1", "1-272": "1", "0-273": "1"})
    from research_tracker.store import Store
    tags = sred_mod.load_tags(Store([str(root)]).project(key))
    assert tags == {"Protocol v2.docx": ["270", "272"], "notes/lab notebook.pdf": ["273"]}
    c.post(f"/p/{key}/sred/generate", {"year": str(_date.today().year)})
    from docx import Document
    idx = Document(str(root / key / "SR&ED" / str(_date.today().year) / f"SR&ED evidence index {_date.today().year}.docx"))
    cells = [cell.text for t in idx.tables for r in t.rows for cell in r.cells]
    assert "Protocol v2.docx" in cells and "notes/lab notebook.pdf" in cells


def test_time_entry_correction_keeps_history(env):
    c, root = env
    key = c.new_project("P", sred="1")
    c.post(f"/p/{key}/log", {"text": "Ran model", "date": "2026-11-10", "hours": "1"})
    from research_tracker.store import Store
    s = Store([str(root)])
    entry = sred_mod.work_entries(s.items(s.project(key), "timeline"))[0]
    assert "Edit" in c.text(f"/p/{key}/timeline")
    c.post(f"/p/{key}/timeline/{entry['id']}/edit", {"text": "Ran model", "date": "2026-11-10", "activity": "Data Analysis",
                                                       "start": "13:00", "end": "14:30", "hours": ""})
    fixed = sred_mod.work_entries(s.items(s.project(key), "timeline"))[0]
    assert (fixed["activity"], fixed["start"], fixed["end"], fixed["hours"]) == ("Data Analysis", "13:00", "14:30", 1.5)
    assert fixed["created"] == entry["created"]  # original recording time kept
    assert "activity: (none) → Data Analysis" in fixed["history"] and "hours: 1 → 1.5" in fixed["history"]
    # A no-op save adds nothing; automatic entries can't be edited.
    c.post(f"/p/{key}/timeline/{entry['id']}/edit", {"text": "Ran model", "date": "2026-11-10", "activity": "Data Analysis",
                                                       "start": "13:00", "end": "14:30", "hours": "1.5"})
    assert s.items(s.project(key), "timeline")[0]["history"].count("\n") == fixed["history"].count("\n")
    auto = next(t for t in s.items(s.project(key), "timeline") if t["auto"])
    assert c.get(f"/p/{key}/timeline/{auto['id']}/edit").status_code == 404
    c.post(f"/p/{key}/sred/generate", {"year": "2026"})
    from docx import Document
    ts = Document(str(root / key / "SR&ED" / "2026" / "271 Time sheet 2026.docx"))
    text = "\n".join(cell.text for t in ts.tables for r in t.rows for cell in r.cells)
    assert "Ran model *" in text and "activity: (none) → Data Analysis" in text


# --------------------------------------------------------------------------- email import

import mailbox as _mailbox
from email.message import EmailMessage as _Email

from research_tracker import mailimport


def _mbox(path, messages):
    box = _mailbox.mbox(str(path))
    for mid, date, subj, frm, to, cc in messages:
        m = _Email()
        m["Message-ID"], m["Date"], m["Subject"], m["From"], m["To"] = mid, date, subj, frm, to
        if cc:
            m["Cc"] = cc
        m.set_content("Body text that must never be stored.")
        box.add(m)
    box.flush()
    box.close()


def _age(path, seconds=600):
    t = os.path.getmtime(path) - seconds
    os.utime(path, (t, t))


def test_email_import_from_mbox(env):
    c, root = env
    key = c.new_project("Statins")
    c.post(f"/p/{key}/collaborators/new", {"name": "Maria Chen", "email": "maria@uni.ca"})
    folder = root / key / "Correspondence"
    folder.mkdir()
    thread = [
        ("<a1@x>", "Mon, 10 Nov 2026 09:15:00 -0500", "Grace period for statin exposure", "André Amaral <andre@uni.ca>", "Maria Chen <maria@uni.ca>", "lee@uni.ca"),
        ("<a2@x>", "Mon, 10 Nov 2026 11:02:00 -0500", "RE: Grace period for statin exposure", "maria@uni.ca", "andre@uni.ca", ""),
        ("<a3@x>", "Tue, 11 Nov 2026 08:00:00 -0500", "RES: Grace period for statin exposure", "=?utf-8?q?Jo=C3=A3o_Silva?= <joao@uni.br>", "andre@uni.ca", ""),
        ("<b1@x>", "Wed, 12 Nov 2026 10:00:00 -0500", "Data access renewal", "andre@uni.ca", "access@custodian.ca", ""),
    ]
    _mbox(folder / "Statins.mbox", thread)
    page = c.text(f"/p/{key}")
    assert "imported" not in page and (folder / "Statins.mbox").exists()  # just written: wait until settled
    _age(folder / "Statins.mbox")
    page = c.text(f"/p/{key}")  # opening the project imports
    from research_tracker.store import Store
    s = Store([str(root)])
    disc = {d["topic"]: d for d in s.items(s.project(key), "discussions")}
    assert set(disc) == {"Email: Grace period for statin exposure", "Email: Data access renewal"}
    g = disc["Email: Grace period for statin exposure"]
    assert g["date"] == "2026-11-10" and g["collaborator_id"]  # matched Maria
    assert len(g["summary"].splitlines()) == 3 and "From: João Silva" in g["summary"]
    assert "To: Maria Chen · Cc: lee@uni.ca" in g["summary"]
    assert "Body text" not in str(disc)
    assert not (folder / "Statins.mbox").exists()  # deleted after reading (default)
    assert "imported 4 new email(s) into 2 conversation(s)" in page

    # Re-exporting the whole folder later (old emails + one new reply) adds only the new one.
    _mbox(folder / "Statins.mbox", thread + [
        ("<a4@x>", "Thu, 13 Nov 2026 14:30:00 -0500", "RE: Grace period for statin exposure", "andre@uni.ca", "maria@uni.ca", "")])
    _age(folder / "Statins.mbox")
    c.get(f"/p/{key}")
    disc = {d["topic"]: d for d in s.items(s.project(key), "discussions")}
    assert len(disc) == 2 and len(disc["Email: Grace period for statin exposure"]["summary"].splitlines()) == 4


def test_email_import_eml_and_keep_setting(tmp_path):
    app, root = make_app(tmp_path)
    settings = json.loads(open(app.config["SETTINGS_PATH"]).read())
    settings["delete_imported_email"] = False
    open(app.config["SETTINGS_PATH"], "w").write(json.dumps(settings))
    c = Client(app)
    key = c.new_project("P")
    folder = root / key / "Correspondence"
    folder.mkdir()
    m = _Email()
    m["Message-ID"], m["Date"], m["Subject"] = "<e1@x>", "Fri, 14 Nov 2026 16:00:00 +0000", "Protocol draft"
    m["From"], m["To"] = "a@x.org", "b@x.org"
    m.set_content("hello")
    (folder / "protocol.eml").write_bytes(bytes(m))
    (folder / "broken.mbox").write_bytes(b"\x00not an mbox")
    _age(folder / "protocol.eml")
    _age(folder / "broken.mbox")
    c.post(f"/p/{key}/import-email")
    from research_tracker.store import Store
    s = Store([str(root)])
    topics = [d["topic"] for d in s.items(s.project(key), "discussions")]
    assert topics == ["Email: Protocol draft"]
    assert (folder / "protocol.eml").exists()  # kept: delete turned off
    assert (folder / "broken.mbox").exists()  # nothing readable in it: never deleted
    assert mailimport.thread_key("RE: Fwd: ENC: Protocol draft") == "protocol draft"


def test_time_calendar_feed_and_outlook_batches(env):
    c, root = env
    key = c.new_project("Statins")
    c.post(f"/p/{key}/log", {"text": "Ran model", "date": "2026-11-10", "start": "13:00", "end": "14:30", "activity": "Data Analysis"})
    feed = root / "_Time tracking.ics"
    assert feed.exists() and "SUMMARY:Statins: Data Analysis (1.5 h)" in feed.read_text()
    page = c.text("/")
    assert "Add 1 new time entry to Outlook" in page
    r = c.post("/outlook/time.ics")
    assert r.mimetype == "text/calendar" and b"Ran model" in r.data
    assert "No new time entries to add" in c.text("/")
    c.post(f"/p/{key}/log", {"text": "Wrote methods", "date": "2026-11-11", "hours": "2", "activity": "Conclusions"})
    r = c.post("/outlook/time.ics")
    assert b"Wrote methods" in r.data and b"Ran model" not in r.data  # only new entries in each batch
    assert feed.read_text().count("BEGIN:VEVENT") == 2  # the subscription calendar has everything


def test_non_sred_time_kept_out_of_sred_totals(env):
    c, root = env
    key = c.new_project("P", sred="1")
    assert "<option>Non-SR&amp;ED</option>" in c.text(f"/p/{key}/timeline")  # both log forms offer it
    assert "<option>Data Analysis</option>" in c.text(f"/p/{key}/timeline")
    c.post(f"/p/{key}/log", {"text": "Analysis", "date": "2026-11-10", "hours": "3", "activity": "Data Analysis"})
    c.post(f"/p/{key}/log", {"text": "Teaching", "date": "2026-11-10", "hours": "2", "activity": "Non-SR&ED"})
    c.post(f"/p/{key}/log", {"text": "Unsure", "date": "2026-11-10", "hours": "1"})
    c.post(f"/p/{key}/sred/generate", {"year": "2026"})
    from docx import Document
    doc = Document(str(root / key / "SR&ED" / "2026" / "271 Time sheet 2026.docx"))
    text = "\n".join(p.text for p in doc.paragraphs) + "\n".join(cl.text for t in doc.tables for r in t.rows for cl in r.cells)
    assert "SR&ED hours: 3" in text and "All hours recorded: 6" in text
    assert "Non-SR&ED" in text and "(not classified)" in text
    page = c.text(f"/p/{key}")
    # Only SR&ED-eligible time counts; Non-SR&ED and unclassified time are shown apart.
    assert "<strong>3 SR&amp;ED hours</strong>" in page and "2 h not SR&amp;ED" in page
    assert "1 h in 1 entry without an activity (not counted)" in page
    assert "6 hours logged (3 h SR&amp;ED)" in c.text(f"/p/{key}/timeline")


# --------------------------------------------------------------------------- file activity

import subprocess as _sp
from datetime import datetime as _dt, timedelta as _td

from research_tracker import activity


def _touch(path, when):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("x")
    ts = when.timestamp()
    os.utime(path, (ts, ts))


def test_activity_watcher_records_saves_and_commits(tmp_path):
    from research_tracker.store import Store
    root = tmp_path / "Projetos" / "Current"
    root.mkdir(parents=True)
    s = Store([str(root)], "A")
    key = s.create_project("Statins")
    proj = s.project(key)
    pdir = root / key
    now = _dt(2026, 11, 20, 18, 0)
    _touch(pdir / "manuscript" / "draft.docx", now - _td(days=2))      # recent: backfilled on first look
    _touch(pdir / "manuscript" / "old.docx", now - _td(days=40))       # old: not backfilled
    _touch(pdir / "papers" / "mine.md", now - _td(hours=1))            # app-managed folder: ignored
    _touch(pdir / "code" / ".Rhistory", now - _td(hours=1))            # hidden: ignored
    repo = pdir / "code"
    _sp.run(["git", "init", "-q", str(repo)], check=True)
    _touch(repo / "analysis.R", now - _td(hours=3))
    env = {**os.environ, "GIT_AUTHOR_DATE": (now - _td(hours=3)).isoformat(), "GIT_COMMITTER_DATE": (now - _td(hours=3)).isoformat(),
           "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "A", "GIT_COMMITTER_EMAIL": "a@x"}
    _sp.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
    _sp.run(["git", "-C", str(repo), "commit", "-q", "-m", "Cox model with grace period"], check=True, env=env)

    w = activity.Watcher(str(tmp_path / "state.json"))
    assert w.scan_project(proj, now=now.timestamp()) >= 3
    evs = activity.read_events(proj, "2026-01-01")
    paths = {e.get("path") for e in evs if e["kind"] == "file"}
    assert paths == {"manuscript/draft.docx", "code/analysis.R"}
    assert any(e["kind"] == "commit" and e["msg"] == "Cox model with grace period" and e["repo"] == "code" for e in evs)

    # Nothing new: nothing logged. A new save: logged at its save time.
    assert w.scan_project(proj, now=now.timestamp()) == 0
    _touch(pdir / "manuscript" / "draft.docx", now - _td(minutes=10))
    (pdir / "manuscript" / "draft.docx").write_text("edited")
    os.utime(pdir / "manuscript" / "draft.docx", ((now - _td(minutes=10)).timestamp(),) * 2)
    assert w.scan_project(proj, now=now.timestamp()) == 1
    sessions = activity.load_sessions(proj)
    assert sessions and any(f["path"] == "manuscript/draft.docx" for s in sessions for f in s["files"])


def test_sessions_link_to_time_entries_and_prompt_when_unlogged(tmp_path):
    from research_tracker.store import Store
    s = Store([str(tmp_path)], "A")
    key = s.create_project("P")
    proj = s.project(key)
    base = _dt(2026, 11, 20)
    activity.append_events(proj, [
        {"t": (base + _td(hours=9, minutes=5)).isoformat(), "kind": "file", "path": "code/a.R"},
        {"t": (base + _td(hours=9, minutes=50)).isoformat(), "kind": "commit", "repo": "code", "hash": "abc123", "msg": "Fit model"},
        {"t": (base + _td(hours=10, minutes=10)).isoformat(), "kind": "file", "path": "code/a.R"},
        # 2.5 hours later: a separate session with no time entry
        {"t": (base + _td(hours=14, minutes=2)).isoformat(), "kind": "file", "path": "draft.docx"},
        {"t": (base + _td(hours=15, minutes=40)).isoformat(), "kind": "file", "path": "draft.docx"},
    ])
    activity.write_sessions(proj, today=base.date())
    sessions = activity.load_sessions(proj)
    assert [(x["start"][11:16], x["end"][11:16]) for x in sessions] == [("09:05", "10:10"), ("14:02", "14:02"), ("15:40", "15:40")]
    assert activity.suggested_times(sessions[0]) == ("09:00", "10:15") and activity.suggested_times(sessions[1]) == ("14:00", "14:15")
    assert activity.describe(sessions[0]) == "Worked on a.R; commits: Fit model"
    s.log(proj, "Modelling", "work", auto=False, when="2026-11-20", hours=1, activity="Data Analysis", start="09:00", end="10:00")
    entry = next(t for t in s.items(proj, "timeline") if t["text"] == "Modelling")
    ev = activity.evidence_for(entry, sessions)
    assert [f["path"] for f in ev["files"]] == ["code/a.R"] and ev["commits"][0]["msg"] == "Fit model"  # 10:10 within slack
    later = base + _td(days=1)
    pending = activity.unlogged(s, proj, now=later)
    assert all(x["start"] >= "2026-11-20T14" for x in pending) and pending
    activity.dismiss(proj, pending[0]["id"])
    assert len(activity.unlogged(s, proj, now=later)) == len(pending) - 1


def test_unlogged_work_prompt_and_evidence_on_desktop(env):
    c, root = env
    key = c.new_project("Statins", sred="1")
    from research_tracker.store import Store
    s = Store([str(root)], "A")
    proj = s.project(key)
    activity.append_events(proj, [
        {"t": "2026-11-20T09:05:00", "kind": "file", "path": "code/a.R"},
        {"t": "2026-11-20T09:40:00", "kind": "commit", "repo": "code", "hash": "abc123", "msg": "Fit model"},
        {"t": "2026-11-20T14:02:00", "kind": "file", "path": "draft.docx"},
    ])
    activity.write_sessions(proj, today=_dt(2026, 11, 21).date())
    import research_tracker.activity as act_mod
    real = act_mod.unlogged
    act_mod.unlogged = lambda store, p, now=None: real(store, p, now=_dt(2026, 11, 21))
    try:
        page = c.text("/")
        assert "Work without a time entry" in page and "Worked on a.R; commits: Fit model" in page
        sid = re.search(r'/activity/([0-9T]+)/log', page).group(1)
        c.post(f"/p/{key}/activity/{sid}/log", {"text": "Model fitting", "activity": "Data Analysis", "start": "09:00", "end": "09:45"})
        page = c.text("/")
        assert "Worked on a.R" not in page and "Worked on draft.docx" in page  # logged session gone, other remains
        sid2 = re.search(r'/activity/([0-9T]+)/log', page).group(1)
        c.post(f"/p/{key}/activity/{sid2}/dismiss")
        assert "Work without a time entry" not in c.text("/")
    finally:
        act_mod.unlogged = real
    entry = next(t for t in s.items(proj, "timeline") if t["text"] == "Model fitting")
    assert entry["source"] == "activity" and entry["hours"] == 0.75
    assert "commit abc123 in code: Fit model" in c.text(f"/p/{key}/timeline/{entry['id']}/edit")
    c.post(f"/p/{key}/sred/generate", {"year": "2026"})
    from docx import Document
    doc = Document(str(root / key / "SR&ED" / "2026" / "273 Project records 2026.docx"))
    text = "\n".join(cl.text for t in doc.tables for r in t.rows for cl in r.cells)
    assert "Evidence: 09:05 code/a.R; 09:40 commit abc123: Fit model" in text


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores file permissions")
def test_blocked_folder_is_explained_and_calendar_untouched(env):
    c, root = env
    key = c.new_project("P")
    c.post(f"/p/{key}/log", {"text": "Work", "date": "2026-11-10", "hours": "1"})
    feed = root / "_Time tracking.ics"
    before = feed.read_text()
    os.chmod(root, 0o000)
    try:
        page = c.text("/")
        assert "macOS is blocking access" in page
    finally:
        os.chmod(root, 0o755)
    assert feed.read_text() == before


def test_calendar_never_replaced_with_empty_when_no_projects_visible(tmp_path):
    from research_tracker import timecal
    from research_tracker.store import Store
    (tmp_path / "_Time tracking.ics").write_text("existing")
    assert timecal.write_feed(Store([str(tmp_path)])) is None
    assert (tmp_path / "_Time tracking.ics").read_text() == "existing"


# --------------------------------------------------------------------------- shared timer

def test_desktop_timer_start_change_stop(env):
    c, root = env
    key = c.new_project("Statins")
    assert "Start timer" in c.text("/")
    c.post("/timer", {"action": "start", "project": key, "note": "", "activity": ""})
    state = json.loads((root / "_Running timer.json").read_text())
    assert state["key"] == key and state["started"].endswith("Z")
    page = c.text(f"/p/{key}")
    assert "timerbar" in page and "activity: decided for you" in page  # bar on every page
    r = c.post("/timer/stop")  # no activity chosen: stops anyway, the activity is suggested later
    assert not (root / "_Running timer.json").exists() and "/timeline/" in r.headers["Location"]
    c.post("/timer", {"action": "start", "project": key, "note": "", "activity": ""})
    r = c.post("/timer", {"action": "stop", "note": "Cohort definition", "activity": "Study Design"})
    assert not (root / "_Running timer.json").exists()
    from research_tracker.store import Store
    s = Store([str(root)])
    e = next(t for t in s.items(s.project(key), "timeline") if t["source"] == "timer" and t["text"] == "Cohort definition")
    assert e["activity"] == "Study Design" and e["start"]
    assert "timerbar" not in c.text("/")


def test_timer_started_on_phone_shows_on_desktop(env):
    c, root = env
    key = c.new_project("Statins")
    started = (_dt.now() - _td(minutes=75)).astimezone().astimezone(__import__("datetime").timezone.utc)
    (root / "_Running timer.json").write_text(json.dumps({"key": key, "title": "Statins", "activity": "Data Analysis",
        "note": "Phone session", "started": started.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"}))
    page = c.text("/")
    assert "1h 15m" in page and "Phone session" in page and "Data Analysis" in page
    c.post("/timer/stop")
    from research_tracker.store import Store
    s = Store([str(root)])
    e = next(t for t in s.items(s.project(key), "timeline") if t["source"] == "timer")
    assert 1.2 <= e["hours"] <= 1.3 and e["text"] == "Phone session"


def test_menu_bar_text():
    from research_tracker.menubar import menu_state
    assert menu_state(None) == ("⏱", "No timer running", False)
    started = (_dt(2026, 11, 30, 9, 0)).astimezone().astimezone(__import__("datetime").timezone.utc)
    state = {"key": "p", "title": "Statins", "activity": "Statistical/Mathematical Modeling", "note": "Cox model",
             "started": started.strftime("%Y-%m-%dT%H:%M:%S.000Z")}
    title, status, on = menu_state(state, now=_dt(2026, 11, 30, 10, 23))
    assert title == "⏱ 1:23 · Statistical/Mathemati…" and status == "Statins: Cox model" and on
    assert menu_state({**state, "activity": ""}, now=_dt(2026, 11, 30, 9, 5))[0] == "⏱ 0:05"  # decided for you later
    assert menu_state({**state, "activity": "Non-SR&ED"}, now=_dt(2026, 11, 30, 9, 5))[0] == "⏱ 0:05 · Not SR&ED"


def test_editing_times_recomputes_duration(env):
    c, root = env
    key = c.new_project("P")
    c.post(f"/p/{key}/log", {"text": "Work", "date": "2026-11-10", "start": "13:00", "end": "14:00"})
    from research_tracker.store import Store
    s = Store([str(root)])
    e = sred_mod.work_entries(s.items(s.project(key), "timeline"))[0]
    assert e["hours"] == 1.0
    # The form sends the old duration back unchanged with new times: duration follows the times.
    c.post(f"/p/{key}/timeline/{e['id']}/edit", {"text": "Work", "date": "2026-11-10", "start": "13:00", "end": "15:30", "hours": "1"})
    e = sred_mod.work_entries(s.items(s.project(key), "timeline"))[0]
    assert e["hours"] == 2.5 and "hours: 1 → 2.5" in e["history"]
    # A duration typed by hand (times unchanged) is kept.
    c.post(f"/p/{key}/timeline/{e['id']}/edit", {"text": "Work", "date": "2026-11-10", "start": "13:00", "end": "15:30", "hours": "2"})
    assert sred_mod.work_entries(s.items(s.project(key), "timeline"))[0]["hours"] == 2.0
    assert c.get("/timer.json").get_json() == {"timer": None}


def test_backdated_start(env):
    c, root = env
    key = c.new_project("Old cohort", started="2024-03-01")
    proj = __import__("research_tracker.store", fromlist=["Store"]).Store([str(root)], "Alice").project(key)
    assert proj["started"] == "2024-03-01" and proj["created"].startswith(__import__("datetime").date.today().isoformat())
    assert "Started 2024-03-01" in c.text(f"/p/{key}")
    # Changing it later keeps the record of when it was added, and notes the change on the timeline.
    c.post(f"/p/{key}/edit", {"title": "Old cohort", "status": "active", "started": "2023-09-15"})
    from research_tracker.store import Store
    s = Store([str(root)], "Alice")
    proj = s.project(key)
    assert proj["started"] == "2023-09-15" and proj["meta"]["created"] == proj["created"]
    assert any(t["text"] == "Start date set to 2023-09-15 (was 2024-03-01)" for t in s.items(proj, "timeline"))
    # Saving without touching it changes nothing.
    n = len(s.items(proj, "timeline"))
    c.post(f"/p/{key}/edit", {"title": "Old cohort", "status": "active", "started": "2023-09-15"})
    assert len(s.items(s.project(key), "timeline")) == n


def test_errors_show_their_details(env):
    c, root = env
    from research_tracker import views
    app = c.c.application
    app.config["PROPAGATE_EXCEPTIONS"] = False

    @app.route("/_boom")
    def boom():
        raise ValueError("something specific broke")
    r = c.get("/_boom")
    assert r.status_code == 500 and "something specific broke" in r.get_data(as_text=True)


def test_sred_pdf_with_a_very_long_entry(tmp_path):
    """A time entry with a very long description (e.g. many emails folded in) still fits in the PDF."""
    from research_tracker.store import Store
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("P", "", "active", "")
    proj = store.project(key)
    store.update_project(proj, sred=True)
    proj = store.project(key)
    long_text = "Drafted protocol\n" + "\n".join(f"- Email 09:{i % 60:02d}: Subject number {i} (with Maureen; topic Methods)"
                                                for i in range(400))
    store.log(proj, long_text, kind="work", auto=False, when="2026-11-10", hours=8, start="08:00", end="16:00",
              activity="Study Design")
    written = sred_mod.generate(store, proj, 2026)
    assert any("273 Project records" in w for w in written)
    from docx import Document
    doc = Document(str(root / key / "SR&ED" / "2026" / "273 Project records 2026.docx"))
    cells = " ".join(cl.text for t in doc.tables for r in t.rows for cl in r.cells)
    assert "Subject number 399" in cells  # the Word version keeps everything


def test_second_computer_leaves_automatic_work_to_the_main_one(tmp_path):
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("P", sred="1")
    path = tmp_path / "settings-Alice.json"
    settings = json.loads(path.read_text())
    settings["main_computer"] = False
    path.write_text(json.dumps(settings))
    c.post(f"/p/{key}/log", {"text": "Timer work", "date": "2026-12-02", "start": "09:00", "end": "10:00",
                             "activity": "Study Design"})
    c.get("/")
    assert not (root / "_Time for Outlook.json").exists() and not (root / "_Time tracking.ics").exists()
    assert not (root / key / "SR&ED").exists()
    assert "Timer work" in c.text(f"/p/{key}/timeline")  # it still shows and edits everything
    # The main computer does it.
    settings["main_computer"] = True
    path.write_text(json.dumps(settings))
    c.post(f"/p/{key}/log", {"text": "More", "date": "2026-12-02", "start": "11:00", "end": "12:00"})
    c.get("/")
    assert (root / "_Time for Outlook.json").exists() and (root / key / "SR&ED").exists()
    # The setting is kept when Settings are saved with the box ticked, and turned off when unticked.
    c.post("/settings", {"name": "Alice", "roots": str(root), "main_computer": "1"})
    assert json.loads(path.read_text())["main_computer"] is True
    c.post("/settings", {"name": "Alice", "roots": str(root)})
    assert json.loads(path.read_text())["main_computer"] is False
