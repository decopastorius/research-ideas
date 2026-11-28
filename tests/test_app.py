import io
import json
import os
import re

import pytest

from research_tracker import create_app, ris
from research_tracker.store import parse_doc, render_doc
from research_tracker.entities import ENTITIES


def make_app(tmp_path, name="Alice", roots=None):
    settings = tmp_path / f"settings-{name}.json"
    root = tmp_path / "Dropbox" / "Research Projects"
    root.mkdir(parents=True, exist_ok=True)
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
