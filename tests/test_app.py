import re

import pytest

from research_tracker import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.sqlite"), "SECRET_KEY": "test"})


class Client:
    """Wraps the Flask test client, handling the CSRF token automatically."""

    def __init__(self, app):
        self.c = app.test_client()

    def token(self):
        with self.c.session_transaction() as s:
            if "csrf_token" not in s:
                s["csrf_token"] = "tok"
            return s["csrf_token"]

    def get(self, *a, **kw):
        return self.c.get(*a, **kw)

    def post(self, url, data=None, **kw):
        data = dict(data or {})
        data.setdefault("csrf_token", self.token())
        return self.c.post(url, data=data, **kw)

    def signup(self, email, name="Test", password="password123"):
        self.post("/auth/register", {"email": email, "name": name, "password": password})
        r = self.post("/auth/login", {"email": email, "password": password})
        assert r.status_code == 302
        return self

    def new_project(self, title="Idea", **extra):
        r = self.post("/projects/new", {"title": title, **extra})
        return int(re.search(r"/p/(\d+)", r.headers["Location"]).group(1))


@pytest.fixture
def alice(app):
    return Client(app).signup("alice@example.com", "Alice")


@pytest.fixture
def bob(app):
    return Client(app).signup("bob@example.com", "Bob")


def test_requires_login(app):
    r = app.test_client().get("/")
    assert r.status_code == 302 and "/auth/login" in r.headers["Location"]


def test_csrf_enforced(alice):
    r = alice.c.post("/projects/new", data={"title": "x"})
    assert r.status_code == 400


def test_project_lifecycle_and_sections(alice):
    pid = alice.new_project("Sparse attention", summary="Can we prune?", tags="ml, efficiency")
    page = alice.get(f"/p/{pid}").get_data(as_text=True)
    assert "Sparse attention" in page and "efficiency" in page

    alice.post(f"/p/{pid}/hypotheses/new", {"statement": "Pruning 50% keeps accuracy", "status": "open"})
    alice.post(f"/p/{pid}/experiments/new", {"title": "Run on GLUE", "hypothesis_id": "1", "outcome": "supports"})
    alice.post(f"/p/{pid}/papers/new", {"title": "Attention Is All You Need", "authors": "Vaswani; Shazeer",
                                         "year": "2017", "doi": "10.48550/arXiv.1706.03762"})
    alice.post(f"/p/{pid}/collaborators/new", {"name": "Dr. Lee", "affiliation": "MIT"})
    alice.post(f"/p/{pid}/discussions/new", {"date": "2026-11-20", "collaborator_id": "1",
                                              "summary": "Lee keen on co-authoring"})
    alice.post(f"/p/{pid}/actions/new", {"text": "Email Lee the draft", "due_date": "2026-12-01"})
    alice.post(f"/p/{pid}/opportunities/new", {"name": "NeurIPS", "kind": "venue", "deadline": "2099-01-01"})

    page = alice.get(f"/p/{pid}").get_data(as_text=True)
    for s in ["Pruning 50%", "Run on GLUE", "Tests hypothesis: Pruning", "Attention Is All You Need",
              "Dr. Lee", "With: Dr. Lee", "Email Lee the draft", "NeurIPS"]:
        assert s in page, s

    # Marking a hypothesis supported is recorded on the timeline as a milestone.
    alice.post(f"/p/{pid}/hypotheses/1/edit", {"statement": "Pruning 50% keeps accuracy", "status": "supported"})
    tl = alice.get(f"/p/{pid}/timeline").get_data(as_text=True)
    assert "Hypothesis marked supported" in tl
    assert "2026-11-20" in tl  # discussion logged on its own date

    # Toggle action done.
    alice.post(f"/p/{pid}/actions/1/toggle")
    assert "Task done" in alice.get(f"/p/{pid}/timeline").get_data(as_text=True)


def test_manual_log_and_hours(alice):
    pid = alice.new_project()
    alice.post(f"/p/{pid}/log", {"text": "Wrote related work", "date": "2026-11-01", "hours": "2.5"})
    alice.post(f"/p/{pid}/log", {"text": "Bad date", "date": "nope"})
    tl = alice.get(f"/p/{pid}/timeline").get_data(as_text=True)
    assert "Wrote related work" in tl and "2.5 hours logged" in tl and "Bad date" not in tl
    manual_only = alice.get(f"/p/{pid}/timeline?auto=0").get_data(as_text=True)
    assert "Project created" not in manual_only


def test_validation(alice):
    pid = alice.new_project()
    r = alice.post(f"/p/{pid}/hypotheses/new", {"statement": ""})
    assert r.status_code == 200 and "Statement is required" in r.get_data(as_text=True)
    alice.post(f"/p/{pid}/papers/new", {"title": "X", "url": "javascript:alert(1)", "status": "bogus"})
    page = alice.get(f"/p/{pid}").get_data(as_text=True)
    assert 'href="javascript:' not in page


def test_sharing_and_permissions(app, alice, bob):
    pid = alice.new_project("Secret idea")
    # Bob cannot see it, and gets a 404 rather than a 403 (no probing).
    assert bob.get(f"/p/{pid}").status_code == 404
    assert "Secret idea" not in bob.get("/").get_data(as_text=True)
    assert "Secret idea" not in bob.get("/search?q=Secret").get_data(as_text=True)

    alice.post(f"/p/{pid}/members", {"op": "add", "email": "bob@example.com", "role": "viewer"})
    assert bob.get(f"/p/{pid}").status_code == 200
    assert bob.post(f"/p/{pid}/hypotheses/new", {"statement": "x"}).status_code == 403
    assert bob.post(f"/p/{pid}/members", {"op": "add", "email": "bob@example.com", "role": "owner"}).status_code == 403

    alice.post(f"/p/{pid}/members", {"op": "role", "user_id": "2", "role": "editor"})
    assert bob.post(f"/p/{pid}/hypotheses/new", {"statement": "Bob's idea"}).status_code == 302
    assert bob.post(f"/p/{pid}/delete", {"confirm_title": "Secret idea"}).status_code == 403

    # Last owner cannot be demoted or removed.
    alice.post(f"/p/{pid}/members", {"op": "remove", "user_id": "1"})
    assert alice.get(f"/p/{pid}").status_code == 200


def test_cross_project_ids_rejected(alice):
    p1 = alice.new_project("One")
    p2 = alice.new_project("Two")
    alice.post(f"/p/{p1}/hypotheses/new", {"statement": "H in one"})
    # Can't edit project one's item through project two's URL.
    assert alice.get(f"/p/{p2}/hypotheses/1/edit").status_code == 404
    # Can't link an experiment in project two to project one's hypothesis.
    alice.post(f"/p/{p2}/experiments/new", {"title": "E", "hypothesis_id": "1"})
    assert "Tests hypothesis" not in alice.get(f"/p/{p2}").get_data(as_text=True)


def test_dashboard_pipeline_deadlines_actions(alice):
    pid = alice.new_project("Pipeline idea", status="writing")
    alice.post(f"/p/{pid}/opportunities/new", {"name": "ICML 2027", "deadline": "2026-12-15"})
    alice.post(f"/p/{pid}/actions/new", {"text": "Find a statistician", "kind": "question"})
    page = alice.get("/").get_data(as_text=True)
    assert "Pipeline idea" in page and "Find a statistician" in page
    alice.post(f"/p/{pid}/status", {"status": "submitted", "back": "https://evil.example/"})
    tl = alice.get(f"/p/{pid}/timeline").get_data(as_text=True)
    assert "writing → submitted" in tl


def test_open_redirect_blocked(alice):
    pid = alice.new_project()
    r = alice.post(f"/p/{pid}/status", {"status": "active", "back": "//evil.example/"})
    assert "evil" not in r.headers["Location"]
    r = alice.post("/auth/login?next=//evil.example", {"email": "alice@example.com", "password": "password123"})
    assert "evil" not in r.headers["Location"]


def test_exports(alice):
    pid = alice.new_project("Export me")
    alice.post(f"/p/{pid}/papers/new", {"title": "Deep Residual Learning", "authors": "He; Zhang", "year": "2016"})
    alice.post(f"/p/{pid}/hypotheses/new", {"statement": "Residuals help"})
    bib = alice.get(f"/p/{pid}/papers.bib").get_data(as_text=True)
    assert "@article{he2016deep," in bib and "author = {He and Zhang}" in bib
    md = alice.get(f"/p/{pid}/export.md").get_data(as_text=True)
    assert md.startswith("# Export me") and "## Hypotheses" in md and "Residuals help" in md


def test_delete_project_requires_confirmation(alice):
    pid = alice.new_project("Doomed")
    alice.post(f"/p/{pid}/delete", {"confirm_title": "wrong"})
    assert alice.get(f"/p/{pid}").status_code == 200
    alice.post(f"/p/{pid}/delete", {"confirm_title": "Doomed"})
    assert alice.get(f"/p/{pid}").status_code == 404


def test_registration_can_be_closed(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "c.sqlite"), "ALLOW_REGISTRATION": False})
    c = Client(app)
    c.post("/auth/register", {"email": "x@example.com", "name": "X", "password": "password123"})
    r = c.post("/auth/login", {"email": "x@example.com", "password": "password123"})
    assert r.status_code == 200  # login failed: no account was created
