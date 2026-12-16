"""A summary of one tax year's SR&ED work across the projects you'll claim, for filling in CRA form T661.

Hours: the total, by project, by activity (overall and per project), by month and by week. For each
project: what T661 Part 2 asks (title, dates, a suggested field of science, drafts of lines 242, 244
and 246 with word counts, the evidence types on record for lines 270-277) and a checklist of what to
settle before filing. The supporting evidence itself stays in each project's folder (the yearly SR&ED
documents), to be produced if CRA asks for it.
"""
import os
import re
from datetime import date, timedelta

from . import sred
from .entities import ENTITIES, NON_SRED, SECTION_SRED_LINES, SRED_ACTIVITIES, SRED_LINES

FOLDER = "SR&ED summaries"
LIMITS = {"242": 350, "244": 700, "246": 350}
LINE_TITLES = {
    "242": "What scientific or technological uncertainties did you attempt to overcome?",
    "244": "What work did you perform in the tax year to overcome the uncertainties described in line 242?",
    "246": "What scientific or technological advancements did you achieve or attempt to achieve?",
}
FIELD_OF_SCIENCE = "3.03 Health sciences (or 3.02 Clinical medicine): check against CRA's list of field codes"
QUARTERS = [("Q1", "January to March", ("01", "02", "03")), ("Q2", "April to June", ("04", "05", "06")),
            ("Q3", "July to September", ("07", "08", "09")), ("Q4", "October to December", ("10", "11", "12"))]


def _h(x):
    return sred.fmt_hours(round(x, 2))


def _words(text):
    return len(re.findall(r"\S+", text or ""))


def _split(entries):
    sr = sum(e["hours"] or 0 for e in entries if e["activity"] in SRED_ACTIVITIES)
    non = sum(e["hours"] or 0 for e in entries if e["activity"] == NON_SRED)
    unc = sum(e["hours"] or 0 for e in entries if not e["activity"])
    return sr, non, unc


def weeks_of(year):
    """Monday of each week that has a day in `year`."""
    d = date(year, 1, 1)
    d -= timedelta(days=d.weekday())
    out = []
    while d <= date(year, 12, 31):
        out.append(d)
        d += timedelta(days=7)
    return out


def _bar(h, top, width=20):
    return "\u2588" * max(1 if h else 0, round(width * h / top)) if top else ""


def draft_242(store, proj):
    if (proj.get("uncertainty") or "").strip():
        return proj["uncertainty"].strip(), False
    hyps = [h["statement"] for h in store.items(proj, "hypotheses")]
    aim = (proj.get("objectives") or proj.get("summary") or "").strip()
    text = (f"The project set out to {aim[0].lower() + aim[1:] if aim else '[state the objective]'}"
            .rstrip(".") + ". ")
    if hyps:
        text += ("Existing knowledge and standard practice could not establish whether "
                 + "; whether ".join(h.rstrip(".") for h in hyps[:4]) + ". ")
    text += ("[Add: what the knowledge base (literature, guidelines, your team's experience) did and did not show, "
             "and why a competent professional in the field could not resolve this by routine methods.]")
    return text, True


def draft_244(store, proj, year, entries):
    if (proj.get("work_performed") or "").strip():
        return proj["work_performed"].strip(), False
    analyses = store.items(proj, "analyses")
    parts = []
    for q, label, months in QUARTERS:
        es = [e for e in entries if e["date"][5:7] in months]
        if not es:
            continue
        acts = sred.hours_by([e for e in es if e["activity"] in SRED_ACTIVITIES], lambda e: e["activity"])
        top = ", ".join(f"{a.lower()} ({_h(h)} h)" for a, h in sorted(acts.items(), key=lambda x: -x[1])[:3])
        done = [a["title"] for a in analyses if (a.get("date") or sred.day(a["created"]))[:7] in
                {f"{year}-{m}" for m in months}]
        line = f"{label}: {top or 'work recorded'}"
        if done:
            line += "; analyses: " + "; ".join(done[:4])
        parts.append(line + ".")
    text = " ".join(parts) or "[No SR&ED work recorded in this year.]"
    text += (" [Edit into a chronological account: the hypotheses tested, the experiments and analyses run, "
             "what each showed and how it changed the next step.]")
    return text, True


def draft_246(store, proj):
    if (proj.get("advancements") or "").strip():
        return proj["advancements"].strip(), False
    found = []
    for h in store.items(proj, "hypotheses"):
        if h["status"] in ("supported", "refuted", "revised"):
            found.append(f"the hypothesis that {h['statement'].rstrip('.')[0].lower() + h['statement'].rstrip('.')[1:]} "
                         f"was {h['status']}")
    for a in store.items(proj, "analyses"):
        if a.get("outcome") in ("supports", "refutes", "inconclusive") and a.get("result"):
            found.append(f"{a['title']}: {a['result'].strip().rstrip('.')}")
    text = ("The work established that " + "; ".join(found[:5]) + ". ") if found else ""
    text += ("[Add: the new knowledge gained, including negative or inconclusive results, and how it advances what "
             "was known before.]")
    return text, True


def evidence(store, proj, year):
    """[(line, label, what's on record)] for T661 lines 270-277."""
    counts = {k: len(store.items(proj, k)) for k in ENTITIES}
    counts["timeline"] = len(store.items(proj, "timeline"))
    out = []
    for line, label in SRED_LINES.items():
        recs = [f"{'time entries' if k == 'timeline' else ENTITIES[k].plural.lower()}: {counts[k]}"
                for k, lines in SECTION_SRED_LINES.items() if line in lines and counts.get(k)]
        out.append((line, label, ", ".join(recs) or "nothing recorded"))
    return out


def build(store, projects, year, claimant="", today=None):
    today = today or date.today()
    year = int(year)
    d = sred.Doc(f"SR&ED summary {year}", "summary", ", ".join(p["title"] for p in projects) or "(no projects)")
    per = {p["key"]: sred.work_entries(store.items(p, "timeline"), year) for p in projects}
    every = [e for es in per.values() for e in es]
    sr, non, unc = _split(every)
    weeks = weeks_of(year)
    week_sr = {w: 0.0 for w in weeks}
    week_all = {w: 0.0 for w in weeks}
    for e in every:
        dt = date.fromisoformat(e["date"])
        w = dt - timedelta(days=dt.weekday())
        if w in week_all:
            week_all[w] += e["hours"] or 0
            if e["activity"] in SRED_ACTIVITIES:
                week_sr[w] += e["hours"] or 0
    worked = [w for w in weeks if week_all[w]]
    busiest = max(weeks, key=lambda w: week_sr[w]) if worked else None

    d.kv([("Tax year", f"{year}-01-01 to {year}-12-31"), ("Investigator", claimant),
          ("Projects included", str(len(projects))), ("SR&ED hours", _h(sr)),
          ("Other research hours (not SR&ED)", _h(non)), ("Not classified yet", _h(unc)),
          ("All research hours recorded", _h(sr + non + unc)),
          ("SR&ED share of research hours", f"{100 * sr / (sr + non + unc):.0f}%" if sr + non + unc else ""),
          ("Weeks with research recorded", str(len(worked))),
          ("Average SR&ED hours per week worked", _h(sr / len(worked)) if worked else ""),
          ("Busiest week", f"{busiest} ({_h(week_sr[busiest])} h SR&ED)" if busiest else "")])
    d.p("Hours come from Research Tracker's dated time entries (timer, logged work, file activity, emails and "
        "reconstructed file history), each reviewed by the investigator; the supporting evidence for each project "
        "is kept in its folder and available on request.", muted=True)

    # Before filing
    unreviewed = sum(1 for e in every if e.get("activity_by") == "auto" and not (e.get("history") or "").strip())
    recon = sum(1 for e in every if e.get("source") == "reconstructed")
    no_times = sum(1 for e in every if not e.get("start"))
    checks = []
    def n_entries(n):
        return f"{n} entr{'y' if n == 1 else 'ies'}"
    if unc:
        n = sum(1 for e in every if not e['activity'])
        checks.append(f"{n_entries(n)} ({_h(unc)} h) {'has' if n == 1 else 'have'} no activity: classify "
                      f"{'it' if n == 1 else 'them'}, or {'it doesn' if n == 1 else 'they don'}'t count.")
    if unreviewed:
        checks.append(f"{n_entries(unreviewed)} with a suggested activity not yet reviewed: confirm or correct them.")
    if recon:
        checks.append(f"{n_entries(recon)} reconstructed from file history afterwards: check their times.")
    if no_times:
        checks.append(f"{n_entries(no_times)} with hours but no start and end times.")
    for p in projects:
        if not p.get("sred"):
            checks.append(f"{p['title']} isn't marked as an SR&ED project (Edit › SR&ED project).")
    checks.append(f"Filing deadline: 15 June {year + 2} if you claim as an individual; for a corporation with a "
                  f"31 December year end, 30 June {year + 2} (18 months after the year end).")
    checks.append("Have the claimant entity confirmed (an individual or a professional corporation; hospitals and "
                  "universities can't claim), and deduct any grants received for the work (government assistance).")
    d.h("Before you file")
    d.bullets(checks)

    d.h("Hours by project")
    d.table(["Project", "SR&ED", "Not SR&ED", "Not classified", "Total"],
            [[p["title"], *[_h(x) for x in _split(per[p["key"]])], _h(sum(_split(per[p["key"]])))] for p in projects],
            [40, 15, 15, 15, 15])
    d.h("SR&ED hours by activity")
    acts = sred.hours_by([e for e in every if e["activity"] in SRED_ACTIVITIES], lambda e: e["activity"])
    d.table(["Activity", "Hours", "Share"], [[a, _h(acts[a]), f"{100 * acts[a] / sr:.0f}%"] for a in SRED_ACTIVITIES
                                             if a in acts], [55, 20, 25])
    d.h("SR&ED hours by activity and project")
    used = [a for a in SRED_ACTIVITIES if a in acts]
    d.table(["Project"] + used, [[p["title"]] + [_h(sred.hours_by(per[p["key"]], lambda e: e["activity"]).get(a, 0))
                                                for a in used] for p in projects])
    d.h("Hours by month")
    months = {f"{year}-{m:02d}": [0.0, 0.0] for m in range(1, 13)}
    for e in every:
        m = months[e["date"][:7]]
        m[1] += e["hours"] or 0
        if e["activity"] in SRED_ACTIVITIES:
            m[0] += e["hours"] or 0
    d.table(["Month", "SR&ED hours", "All research hours"], [[k, _h(a), _h(b)] for k, (a, b) in months.items()], [40, 30, 30])
    d.h("Hours by week")
    top = max(week_all.values()) if week_all else 0
    d.table(["Week of", "SR&ED hours", "All research hours", ""],
            [[w.isoformat(), _h(week_sr[w]), _h(week_all[w]), _bar(week_all[w], top)] for w in weeks], [20, 18, 22, 40])

    for p in projects:
        es = per[p["key"]]
        d.h(f"Project: {p['title']}")
        last = es[-1]["date"] if es else ""
        d.kv([("Line 200, project title", p["title"]),
              ("Line 202, start date", p.get("started") or sred.day(p["created"])),
              ("Line 204, completion date", last if p["status"] in ("published", "parked") else "ongoing"),
              ("Line 206, field of science or technology", FIELD_OF_SCIENCE),
              ("SR&ED hours this year", _h(_split(es)[0]))])
        for line, (text, drafted) in (("242", draft_242(store, p)), ("244", draft_244(store, p, year, es)),
                                      ("246", draft_246(store, p))):
            n = _words(text)
            d.p(f"Line {line}: {LINE_TITLES[line]}")
            d.p(text)
            d.p(f"{n} words (limit {LIMITS[line]}){' — over the limit' if n > LIMITS[line] else ''}"
                + (". Drafted from the project's records: edit before filing (or fill in the project's SR&ED fields "
                   "and it's used as written)." if drafted else ". From the project's SR&ED fields."), muted=True)
        d.p("Lines 270 to 282, supporting evidence on record (tick these on the form):")
        d.table(["Line", "Evidence type", "On record"], [list(x) for x in evidence(store, p, year)], [10, 50, 40])
    return d


def write(store, projects, year, claimant=""):
    """Write the summary as Word and PDF in `SR&ED summaries/` (first project folder). Returns the Word path."""
    d = build(store, projects, year, claimant)
    folder = os.path.join(store.roots[0], FOLDER)
    os.makedirs(folder, exist_ok=True)
    base = os.path.join(folder, f"SR&ED summary {year}")
    sred.to_docx(d, base + ".docx")
    try:
        sred.to_pdf(d, base + ".pdf")
    except Exception:  # the Word version is the one to edit; a PDF problem mustn't stop it
        pass
    return base + ".docx"
