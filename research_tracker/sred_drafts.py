"""Drafts of a project's SR&ED narrative (T661 lines 242, 244 and 246), written into its fields when empty.

For a project marked as SR&ED, an empty "Technological uncertainty", "Work performed" or
"Advancements" field gets a draft built from the project's records (objective and summary,
hypotheses and their outcomes, analyses and their results, the year's work by quarter and activity).
While you leave a draft as it is, it's kept up to date as the records grow; once you change it, it's
yours and is never touched again. Which fields are drafts is kept in the project (sred_drafted).
"""
import hashlib
import json
from datetime import date

from . import sred
from .entities import SRED_ACTIVITIES

FIELDS = ("uncertainty", "work_performed", "advancements")
QUARTERS = [("January to March", ("01", "02", "03")), ("April to June", ("04", "05", "06")),
            ("July to September", ("07", "08", "09")), ("October to December", ("10", "11", "12"))]


def _lower_first(text):
    text = (text or "").strip().rstrip(".")
    return text[:1].lower() + text[1:] if text else ""


def _h(x):
    return sred.fmt_hours(round(x, 2))


def uncertainty(store, proj):
    hyps = [h["statement"] for h in store.items(proj, "hypotheses")]
    papers = store.items(proj, "papers")
    aim = _lower_first(proj.get("objectives") or proj.get("summary") or "")
    text = f"The project set out to {aim}. " if aim else ""
    if papers:
        text += (f"The published evidence reviewed ({len(papers)} paper{'s' if len(papers) != 1 else ''}) did not "
                 "answer this for the population and setting studied. ")
    if hyps:
        text += ("It could not be established from existing knowledge or by applying standard methods whether "
                 + "; whether ".join(_lower_first(h) for h in hyps[:4]) + ". ")
    text += ("Resolving this required a systematic investigation: defining and testing the hypotheses with analyses "
             "designed for the purpose, as described in the work performed.")
    return text


def work_performed(store, proj, year):
    entries = sred.work_entries(store.items(proj, "timeline"), year)
    analyses = store.items(proj, "analyses")
    parts = []
    for label, months in QUARTERS:
        es = [e for e in entries if e["date"][5:7] in months and e["activity"] in SRED_ACTIVITIES]
        if not es:
            continue
        acts = sred.hours_by(es, lambda e: e["activity"])
        top = ", ".join(f"{a.lower()} ({_h(h)} h)" for a, h in sorted(acts.items(), key=lambda x: -x[1])[:3])
        done = [a for a in analyses if (a.get("date") or sred.day(a["created"]))[:7] in {f"{year}-{m}" for m in months}]
        line = f"From {label} {year}, the work was {top}"
        if done:
            line += "; it included " + "; ".join(
                a["title"] + (f" ({a['outcome']} the hypothesis)" if a.get("outcome") in ("supports", "refutes") else "")
                for a in done[:4])
        parts.append(line + ".")
    if not parts:
        return f"No SR&ED work was recorded on this project in {year}."
    return " ".join(parts)


def advancements(store, proj):
    found = []
    for h in store.items(proj, "hypotheses"):
        if h["status"] in ("supported", "refuted", "revised"):
            found.append(f"the hypothesis that {_lower_first(h['statement'])} was {h['status']}")
    for a in store.items(proj, "analyses"):
        if (a.get("result") or "").strip():
            found.append(f"{a['title']} showed that {_lower_first(a['result'])}")
    if not found:
        return ("The work is under way: the advancement sought is new knowledge on the questions above, whether the "
                "results confirm or refute the hypotheses.")
    return "The work established that " + "; ".join(found[:5]) + ". Negative or unexpected results are also advancements."


def drafts(store, proj, year=None):
    year = year or date.today().year
    return {"uncertainty": uncertainty(store, proj), "work_performed": work_performed(store, proj, year),
            "advancements": advancements(store, proj)}


def _sig(text):
    return hashlib.sha1((text or "").strip().encode()).hexdigest()[:12]


def drafted(proj):
    """{field: signature of the draft written} for the fields that are still Research Tracker's drafts."""
    try:
        return json.loads(proj["meta"].get("sred_drafted") or "{}")
    except ValueError:
        return {}


def is_draft(proj, field):
    d = drafted(proj)
    return field in d and d[field] == _sig(proj.get(field))


def update(store, proj, year=None):
    """Fill empty SR&ED fields with drafts, and refresh drafts you haven't changed. Returns the fields written."""
    if not proj.get("sred") or not proj["writable"]:
        return []
    marks = drafted(proj)
    new = drafts(store, proj, year)
    changes = {}
    for f in FIELDS:
        current = (proj.get(f) or "").strip()
        if not current or (f in marks and marks[f] == _sig(current)):
            if new[f].strip() != current:
                changes[f] = new[f]
            marks[f] = _sig(new[f])
        else:
            marks.pop(f, None)  # yours now
    if changes or json.dumps(marks, sort_keys=True) != json.dumps(drafted(proj), sort_keys=True):
        store.update_project(proj, sred_drafted=json.dumps(marks, sort_keys=True), **changes)
    return list(changes)


def update_all(store, year=None):
    return {p["key"]: update(store, p, year) for p in store.projects()}
