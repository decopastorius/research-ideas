"""Where a year's hours came from, and what may be missing: the Coverage check page.

For each project and month: hours by source (timer, logged by you, emails, file activity, file
history, calendar); emails recorded vs given time; whether its Outlook folder is linked; how far its
reconstruction reached; and hints that point at likely gaps (months with nothing recorded, a
reconstruction that used code commits only, Dropbox's version history running out, no Outlook folder).
"""
from collections import defaultdict
from datetime import date

from . import activity, mailimport, reconstruct, sred

SOURCES = ["timer", "manual", "email", "files", "reconstructed", "calendar", "activity"]
LABELS = {"timer": "Timer", "manual": "Logged by you", "email": "Emails", "files": "File activity",
          "reconstructed": "File history (reconstructed)", "calendar": "Calendar", "activity": "Logged from file activity"}
MONTHS = [f"{m:02d}" for m in range(1, 13)]


def _source(e):
    return e.get("source") or "manual"


def report(store, year, outlook_overview=None):
    year = int(year)
    linked = {}
    for f in outlook_overview or []:
        if f.get("project"):
            linked.setdefault(f["project"]["key"], []).append(f["name"])
    total = defaultdict(float)
    by_month = {m: defaultdict(float) for m in MONTHS}
    projects = []
    for p in sorted(store.projects(), key=lambda p: p["title"].lower()):
        entries = sred.work_entries(store.items(p, "timeline"), year)
        src = defaultdict(float)
        months = defaultdict(float)
        for e in entries:
            h = e["hours"] or 0
            src[_source(e)] += h
            total[_source(e)] += h
            months[e["date"][5:7]] += h
            by_month[e["date"][5:7]][_source(e)] += h
        _, reg = mailimport._registry(p)
        recorded = len(reg.get("messages", []))
        timed = len((reg.get("flags") or {}).get("timed") or [])
        last = (reconstruct.load_state(p).get("last") or {})
        events = [e for e in activity.read_events(p, f"{year}-01-01") if e["t"][:4] == str(year)]
        saves = [e for e in events if e.get("kind") == "file"]
        first_save = min((e["t"][:10] for e in saves), default="")
        hints = []
        if p["status"] in ("seed", "exploring", "active", "writing", "submitted") and not linked.get(p["key"]) \
                and not p["meta"].get("outlook_folder"):
            hints.append("no Outlook folder linked: its emails aren't counted")
        if not last:
            hints.append("earlier work not reconstructed yet")
        elif last.get("error"):
            hints.append(f"reconstruction failed: {last['error'][:80]}")
        elif not last.get("dropbox"):
            hints.append("reconstructed from code commits only (Dropbox wasn't connected): rebuild it")
        else:
            earliest = min((e["date"] for e in entries if _source(e) in ("reconstructed", "files", "activity")), default="")
            if last.get("since", "") <= f"{year}-01-31" and earliest and earliest > f"{year}-03-31":
                hints.append(f"the earliest file work found is {earliest}: Dropbox's version history probably "
                             "doesn't reach further back")
        empty = [m for m in MONTHS if not months.get(m)]
        started = (p.get("started") or "")[:7]
        empty = [m for m in empty if f"{year}-{m}" >= started and f"{year}-{m}" <= date.today().isoformat()[:7]]
        if entries and len(empty) >= 3:
            hints.append("nothing recorded in " + ", ".join(date(year, int(m), 1).strftime("%B") for m in empty[:6])
                         + ("…" if len(empty) > 6 else ""))
        if recorded and timed < recorded and timed == 0:
            hints.append(f"{recorded} emails recorded but none timed: open the Outlook folders page")
        projects.append({"project": p, "hours": round(sum(src.values()), 2), "sources": dict(src),
                         "months": {m: round(months.get(m, 0), 2) for m in MONTHS}, "emails": recorded, "timed": timed,
                         "outlook": linked.get(p["key"]) or ([p["meta"]["outlook_folder"]] if p["meta"].get("outlook_folder") else []),
                         "reconstruct": last, "saves": len(saves), "first_save": first_save, "hints": hints})
    return {"year": year, "total": dict(total), "by_month": {m: dict(v) for m, v in by_month.items()},
            "projects": projects, "sources": SOURCES, "labels": LABELS, "months": MONTHS}
