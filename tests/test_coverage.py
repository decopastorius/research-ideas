"""The coverage check: where the hours came from, and hints about gaps."""
import os
import sys

from research_tracker import coverage
from research_tracker.store import Store


def test_coverage(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    from test_app import Client, make_app
    app, root = make_app(tmp_path)
    c = Client(app)
    key = c.new_project("Ketamine", status="active")
    s = Store([str(root)], "Me")
    p = s.project(key)
    s.update_project(p, started="2026-01-01")
    p = s.project(key)
    for d, h, src in [("2026-01-10", 2, "timer"), ("2026-06-02", 0.25, "email"), ("2026-11-20", 1, "reconstructed")]:
        s.log(p, "w", kind="work", auto=False, when=d, hours=h, start="09:00", end="10:00", source=src, activity="Study Design")
    r = coverage.report(s, 2026)
    row = r["projects"][0]
    assert row["hours"] == 3.25 and row["sources"] == {"timer": 2, "email": 0.25, "reconstructed": 1}
    assert r["by_month"]["01"] == {"timer": 2} and r["total"]["email"] == 0.25
    assert any("no Outlook folder linked" in h for h in row["hints"])
    assert any("not reconstructed yet" in h for h in row["hints"])
    assert any(h.startswith("nothing recorded in February") for h in row["hints"])
    page = c.text("/coverage?year=2026")
    assert "Coverage check 2026" in page and "Meetings in your Outlook calendar are not counted" in page
    assert "Check coverage" in c.text("/settings")
