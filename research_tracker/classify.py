"""Suggest the CRA activity of a time entry from what was actually done during it.

Evidence, all on this computer:

* the files worked on (folder, file type, words in the name), weighted by how often they were saved;
* what code changes do: the identifiers on the lines added in commits made during the entry, and in
  code files changed but not committed yet (code files only; data files are never opened);
* commit messages, the topics of emails folded into the entry, and your own words (timer note);
* with nothing else to go on: what you've mostly been doing on that project lately.

Each piece of evidence votes for activities: the starting votes (RULES) encode what kinds of work
usually are (cohort code -> Data Collection, models -> Statistical/Mathematical Modeling, reading
papers -> Study Design...), and learning.py adds what your corrections teach. The suggestion comes
with the strongest reasons and a confidence. Only the activity and the reason are stored.
"""
import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from . import activity
from .entities import NON_SRED

SD, DC, EX, TE, DA, SM, PR, CO, NS = ("Study Design", "Data Collection", "Experimentation", "Testing", "Data Analysis",
                                      "Statistical/Mathematical Modeling", "Preliminary Results", "Conclusions", NON_SRED)

FOLDERS = {
    "01_protocol": {SD: 3}, "02_literature": {SD: 3}, "03_synthetic_data": {DC: 1, TE: 2}, "04_code": {DC: 0.5, DA: 0.5},
    "05_sandbox": {EX: 3}, "06_results": {PR: 3}, "07_sred_documentation": {NS: 3}, "08_admin": {NS: 3},
    "correspondence": {SD: 0.5},
}
EXTENSIONS = {".pdf": {SD: 1}, ".bib": {SD: 1}, ".ris": {SD: 1}, ".png": {PR: 1}, ".svg": {PR: 1}, ".tiff": {PR: 1},
              ".pptx": {NS: 0.5, PR: 0.5}}
WORDS = [  # (activity, words): a word in a file name, commit message, code change, email topic or your note
    (DC, "cohort inclusion exclusion extract extraction linkage link merge join filter filters adt hospitalization "
         "hospitalizations encounter encounters query queries sql variable variables crosswalk clif mcide dictionary "
         "cleaning clean derive derived build assemble wrangle tidy pivot reshape dedupe flowchart strobe dataset"),
    (SM, "model models modeling modelling regression glm coxph cox lme lmer glmer mixed logistic poisson fit fitting "
         "survival hazard hazards propensity ipw iptw weights weighting gformula marginal bayes bayesian brms stan spline "
         "splines gee gam emulation trial clone censor censoring"),
    (DA, "analysis analyses analyse analyze estimate estimates sensitivity subgroup subgroups descriptive summary "
         "summarise summarize stats statistics kaplan meier incidence prevalence rate rates crude adjusted tabulate"),
    (TE, "test tests testing pytest assert asserts testthat validate validation check checks synthetic qc unittest "
         "fixture fixtures expect"),
    (PR, "plot plots figure figures fig ggplot savefig matplotlib table tables results result output outputs forest "
         "table1 heatmap chart"),
    (EX, "explore exploration exploratory sandbox prototype scratch try trial_run playground"),
    (SD, "protocol sap brief design hypothesis hypotheses aims aim decision literature review reading read paper papers "
         "index uncertainty methods method planning plan question questions knowledge"),
    (CO, "conclusion conclusions interpretation interpret discussion implications"),
    (NS, "manuscript draft submission journal abstract poster slides cover response reviewer reviewers reb ethics irb "
         "agreement contract budget invoice grant funding sred t661 admin teaching lecture"),
]
TOPICS = {"planning": SD, "methods": SD, "planning/methods": SD, "data": DC, "analysis": DA, "results": PR,
          "conclusions": CO, "manuscript": NS, "ethics and admin": NS, "meeting": SD}
CODE_EXT = {".py", ".r", ".sql", ".ipynb", ".do", ".sas", ".jl", ".qmd", ".rmd", ".sh", ".m"}

RULES = defaultdict(dict)  # feature -> {activity: votes}
for _folder, _votes in FOLDERS.items():
    RULES["dir:" + _folder].update(_votes)
for _ext, _votes in EXTENSIONS.items():
    RULES["ext:" + _ext].update(_votes)
for _act, _words in WORDS:
    for _w in _words.split():
        RULES["w:" + _w][_act] = RULES["w:" + _w].get(_act, 0) + 2
WEIGHTS = {"dir": 1.0, "ext": 0.5, "name": 1.0, "code": 0.3, "msg": 1.0, "topic": 1.5, "note": 2.0}


def words(text):
    """Lower-case words of a name or line, with snake_case and camelCase split (cohortFilter -> cohort, filter)."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) >= 2 and not w.isdigit()]


# --------------------------------------------------------------------------- evidence -> features

_diff_cache = {}


def _added_lines(repo, args):
    key = (repo, tuple(args))
    if key not in _diff_cache:
        try:
            r = subprocess.run(["git", "-C", repo] + args, capture_output=True, text=True, timeout=30)
            out = r.stdout if r.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        lines = [l[1:] for l in out.splitlines() if l.startswith("+") and not l.startswith("+++")]
        _diff_cache[key] = lines[:2000]
    return _diff_cache[key]


def code_words(proj, files, commits):
    """Identifiers on the lines added by the commits, and in code files changed but not yet committed."""
    out = []
    for c in commits:
        repo = os.path.join(proj["path"], c["repo"])
        for line in _added_lines(repo, ["show", "--format=", "--unified=0", "--no-color", c["hash"]]):
            out += words(line)
    links = set(activity.linked_repos(proj["path"]))
    for f in files:
        top, _, inner = f["path"].partition("/")
        if top in links and os.path.splitext(inner)[1].lower() in CODE_EXT:
            for line in _added_lines(os.path.join(proj["path"], top), ["diff", "--unified=0", "--no-color", "HEAD", "--", inner]):
                out += words(line)
    return out


def features(entry, evidence, proj=None):
    """Weighted features of an entry: {feature: weight}, and a readable label for each."""
    feats, labels = Counter(), {}

    def add(kind, key, weight, label):
        f = key
        feats[f] += WEIGHTS[kind] * weight
        labels.setdefault(f, label)

    saves = Counter(f["path"] for f in evidence["files"])
    for f in evidence["files"]:
        path = f["path"]
        n = max(1, f.get("saves", 1))
        top = path.split("/")[0].lower() if "/" in path else ""
        if top:
            add("dir", "dir:" + top, n, f"files in {path.split('/')[0]}")
        ext = os.path.splitext(path)[1].lower()
        if ext:
            add("ext", "ext:" + ext, n, f"{ext} files")
        for w in words(os.path.splitext(os.path.basename(path))[0]):
            add("name", "w:" + w, n, f"file {os.path.basename(path)}")
    for c in evidence["commits"]:
        for w in words(c["msg"]):
            add("msg", "w:" + w, 1, f"commit “{c['msg']}”")
    if proj is not None:
        for w in code_words(proj, evidence["files"], evidence["commits"]):
            add("code", "w:" + w, 1, f"code changes ({w})")
    text = entry.get("text") or ""
    for line in text.splitlines():
        m = re.search(r"[Tt]opic:? ([A-Za-z/ ]+?)(?: \(|;|\)|$)", line)
        if m and m.group(1).strip().lower() in TOPICS:
            topic = m.group(1).strip().lower()
            add("topic", "topic:" + topic, 1, f"email about {topic}")
    note = _your_words(entry)
    for w in words(note):
        add("note", "w:" + w, 1, f"your note “{note[:40]}”")
    return feats, labels


def _your_words(entry):
    """The part of the description you wrote (not lines the app added)."""
    first = (entry.get("text") or "").split("\n", 1)[0]
    if entry.get("source") in ("email", "files", "reconstructed") or first.startswith(("Worked on", "Read ", "Email:")):
        return ""
    if first.endswith("(timer)"):
        return ""
    return first


# --------------------------------------------------------------------------- features -> activity

def votes(feature, learned=None):
    """{activity: share} for one feature: the starting votes plus what you've taught it."""
    v = dict(RULES.get(feature, {}))
    for act, n in ((learned or {}).get(feature) or {}).items():
        v[act] = max(0.0, v.get(act, 0) + n)
    total = sum(v.values())
    return {a: n / total for a, n in v.items() if n > 0} if total > 0 else {}


def suggest(feats, labels, learned=None, fallback=None):
    """(activity, confidence 0-1, reason) from weighted features; `fallback` (activity, reason) when nothing votes."""
    scores, why = Counter(), defaultdict(Counter)
    for f, w in feats.items():
        for act, share in votes(f, learned).items():
            scores[act] += w * share
            why[act][labels.get(f, f)] += w * share
    if not scores:
        if fallback:
            return fallback[0], 0.3, fallback[1]
        return SD, 0.2, "nothing recorded to go on (Study Design by default)"
    act, top = scores.most_common(1)[0]
    confidence = top / sum(scores.values())
    if sum(feats.values()) < 2:
        confidence *= 0.7  # little evidence
    reasons = [r for r, _ in why[act].most_common(3)]
    return act, round(confidence, 2), "; ".join(reasons)


def confidence_label(c):
    return "high" if c >= 0.65 else "medium" if c >= 0.45 else "low"


def recent_habit(entries, project_days=14, today=None):
    """(activity, reason) you've mostly recorded on this project lately, or None."""
    today = today or datetime.now().date()
    since = (today - timedelta(days=project_days)).isoformat()
    hours = Counter()
    for t in entries:
        if not t["auto"] and t.get("kind") == "work" and t["date"] >= since and t.get("activity"):
            hours[t["activity"]] += t.get("hours") or 0.25
    if not hours:
        return None
    act = hours.most_common(1)[0][0]
    return act, f"no files recorded; mostly {act} on this project lately"


# --------------------------------------------------------------------------- applying suggestions

AUTO_SOURCES = ("email", "files", "reconstructed")
DAYS = 14
SETTLE_MINUTES = 30  # wait this long after an entry ends: saves and commits just after it still count


def open_to_suggestion(t):
    """An entry whose activity Research Tracker may (re)suggest: no activity yet, or suggested before,
    and not confirmed or edited by you since."""
    if t["auto"] or t.get("kind") != "work":
        return False
    if not t.get("activity"):
        return True  # no activity at all: its hours don't count until it has one
    if (t.get("history") or "").strip():
        return False
    return t.get("activity_by") == "auto" or t.get("source") in AUTO_SOURCES


def evidence_with_saves(proj, entry, events=None):
    """Files (with how many times each was saved) and commits during an entry, from the activity log."""
    win = activity.entry_window(entry)
    if not win:
        return {"files": [], "commits": []}
    slack = timedelta(minutes=activity.TOLERANCE_MINUTES)
    lo, hi = (win[0] - slack).isoformat(), (win[1] + slack).isoformat()
    events = events if events is not None else activity.read_events(proj, (win[0] - slack).date().isoformat())
    files, commits = {}, []
    for e in events:
        if not lo <= e["t"] <= hi:
            continue
        if e["kind"] == "file":
            f = files.setdefault(e["path"], {"path": e["path"], "t": e["t"], "saves": 0})
            f["saves"] += 1
            f["t"] = max(f["t"], e["t"])
        elif e["kind"] == "commit":
            commits.append(e)
    return {"files": list(files.values()), "commits": commits}


def suggestion_for(store, proj, entry, entries=None, learned=None, events=None):
    ev = evidence_with_saves(proj, entry, events)
    feats, labels = features(entry, ev, proj)
    act, conf, reason = suggest(feats, labels, learned, recent_habit(
        [t for t in (entries or []) if t["id"] != entry["id"] and not open_to_suggestion(t)]))
    return act, conf, reason


def apply(store, proj, now=None, learned=None):
    """Suggest (or refresh) the activity of recent entries that are open to it. Returns how many changed."""
    from . import learning
    now = now or datetime.now()
    learned = learned if learned is not None else learning.load(store, proj)
    entries = store.items(proj, "timeline")
    since = (now - timedelta(days=DAYS)).date().isoformat()
    events = activity.read_events(proj, (now - timedelta(days=DAYS + 1)).date().isoformat())
    changed = 0
    all_events = None
    for t in entries:
        if not open_to_suggestion(t):
            continue
        if t["date"] < since:
            # Older entries: only one with no activity at all gets one (unclassified hours don't count)
            if t.get("activity"):
                continue
            if all_events is None:
                all_events = activity.read_events(proj, "2000-01-01")
            act, conf, reason = suggestion_for(store, proj, t, entries, learned, all_events)
            store.save_item(proj, "timeline", {"activity": act, "activity_by": "auto",
                                               "activity_why": f"{reason} ({confidence_label(conf)} confidence)"}, existing=t)
            changed += 1
            continue
        win = activity.entry_window(t)
        if win and win[1] > now - timedelta(minutes=SETTLE_MINUTES):
            continue  # still going, or just ended
        plan = split_plan(proj, t, events, learned)
        if plan and t.get("source") in AUTO_SOURCES and not (t.get("history") or "").strip():
            split_entry(store, proj, t, plan, now=now)  # the app's own entry: split it
            changed += 1
            continue
        act, conf, reason = suggestion_for(store, proj, t, entries, learned, events)
        why = f"{reason} ({confidence_label(conf)} confidence)"
        offer = json.dumps(plan) if plan else ""
        if (t.get("activity"), t.get("activity_by"), t.get("activity_why"), t.get("split_offer") or "") != (act, "auto", why, offer):
            store.save_item(proj, "timeline", {"activity": act, "activity_by": "auto", "activity_why": why,
                                               "split_offer": offer}, existing=t)
            changed += 1
    return changed


def apply_all(store, now=None):
    n = 0
    for proj in store.projects():
        if proj["writable"]:
            try:
                n += apply(store, proj, now)
            except OSError:
                continue
    return n


def suggest_for_session(session, events=(), learned=None, proj=None):
    """(activity, reason) for a work session on its own (entries made by the app from files or file history)."""
    saves = Counter(e["path"] for e in events if e.get("kind") == "file")
    files = [{**f, "saves": saves.get(f["path"], 1)} for f in session["files"]]
    feats, labels = features({}, {"files": files, "commits": session["commits"]}, proj)
    act, conf, reason = suggest(feats, labels, learned)
    return act, f"{reason} ({confidence_label(conf)} confidence)"


# --------------------------------------------------------------------------- mixed entries

SPLIT_DOMINANT = 0.7   # one activity this share of the work: no split
SPLIT_MIN_MINUTES = 20
SPLIT_MIN_SHARE = 0.15
SPLIT_MIN_ENTRY = 60


def _event_activity(proj, e, learned):
    if e["kind"] == "commit":
        ev = {"files": [], "commits": [e]}
    else:
        ev = {"files": [{"path": e["path"], "saves": 1}], "commits": []}
    feats, labels = features({}, ev, proj)
    act, _, reason = suggest(feats, labels, learned) if feats else (None, 0, "")
    return act, reason


def split_plan(proj, entry, events, learned=None):
    """[(start, end, activity, reason)] for a mixed entry, or [] when one activity dominates."""
    win = activity.entry_window(entry)
    if not win or (win[1] - win[0]) < timedelta(minutes=SPLIT_MIN_ENTRY):
        return []
    lo, hi = win[0].isoformat(), win[1].isoformat()
    marks = []
    for e in sorted(events, key=lambda e: e["t"]):
        if lo <= e["t"] <= hi and e["kind"] in ("file", "commit"):
            act, reason = _event_activity(proj, e, learned)
            if act:
                marks.append((datetime.fromisoformat(e["t"]), act, reason))
    if len({a for _, a, _ in marks}) < 2:
        return []
    blocks = []  # [start, end, activity, reasons]
    for i, (t, act, reason) in enumerate(marks):
        if blocks and blocks[-1][2] == act:
            blocks[-1][3].append(reason)
            continue
        boundary = win[0] if not blocks else marks[i - 1][0] + (t - marks[i - 1][0]) / 2
        if blocks:
            blocks[-1][1] = boundary
        blocks.append([boundary, None, act, [reason]])
    blocks[-1][1] = win[1]
    total = (win[1] - win[0]).total_seconds()
    changed = True
    while changed and len(blocks) > 1:  # fold blocks too short to stand alone into a neighbour
        changed = False
        for i, b in enumerate(blocks):
            length = (b[1] - b[0]).total_seconds()
            if length < SPLIT_MIN_MINUTES * 60 or length < SPLIT_MIN_SHARE * total:
                j = i - 1 if i > 0 and (i == len(blocks) - 1 or (blocks[i - 1][1] - blocks[i - 1][0]) >= (blocks[i + 1][1] - blocks[i + 1][0])) else i + 1
                lo_i, hi_i = sorted((i, j))
                keep = blocks[j]
                blocks[lo_i:hi_i + 1] = [[blocks[lo_i][0], blocks[hi_i][1], keep[2], keep[3] + b[3]]]
                changed = True
                break
        merged = []
        for b in blocks:  # neighbours that ended up with the same activity
            if merged and merged[-1][2] == b[2]:
                merged[-1][1], merged[-1][3] = b[1], merged[-1][3] + b[3]
            else:
                merged.append(b)
        blocks = merged
    if len(blocks) < 2:
        return []
    shares = Counter()
    for b in blocks:
        shares[b[2]] += (b[1] - b[0]).total_seconds() / total
    if shares.most_common(1)[0][1] >= SPLIT_DOMINANT:
        return []
    return [(b[0].strftime("%H:%M"), b[1].strftime("%H:%M"), b[2], "; ".join(dict.fromkeys(b[3]))[:200]) for b in blocks]


def split_entry(store, proj, entry, plan, by_you=False, now=None):
    """Turn one entry into one per block of `plan`; the first keeps the entry (and its history)."""
    now = now or datetime.now()
    span = f"{entry['start']}–{entry['end']}"
    note = f"(part of {span}, split by activity" + (" at your request)" if by_you else ")")
    def hours(a, b):
        return round((datetime.strptime(b, "%H:%M") - datetime.strptime(a, "%H:%M")).total_seconds() / 3600, 2)
    first = plan[0]
    text = (entry.get("text") or "").rstrip()
    changes = {"start": first[0], "end": first[1], "hours": hours(first[0], first[1]), "activity": first[2],
               "text": text + "\n" + note, "split_offer": ""}
    if by_you:
        store.amend_time_entry(proj, entry, changes, when=now)
        fresh = store.item(proj, "timeline", entry["id"])
        store.save_item(proj, "timeline", {"activity_by": "", "split_offer": ""}, existing=fresh)
    else:
        store.save_item(proj, "timeline", {**changes, "activity_by": "auto", "activity_why": first[3]}, existing=entry)
    made = [entry["id"]]
    for a, b, act, why in plan[1:]:
        extra = {"activity_by": "", "activity_why": ""} if by_you else {"activity_by": "auto", "activity_why": why}
        iid = store.log(proj, text + "\n" + note, kind="work", auto=False, when=entry["date"], hours=hours(a, b),
                        start=a, end=b, source=entry.get("source") or "manual", activity=act, **extra)
        if by_you:
            t = store.item(proj, "timeline", iid)
            store.save_item(proj, "timeline", {"history": f"{now:%Y-%m-%d %H:%M} by {store.user or 'unknown'}: "
                                                          f"split from the entry {span} (accepted suggestion)"}, existing=t)
        made.append(iid)
    return made


AUTO_CONFIRM_AFTER = timedelta(hours=24)  # time to look at a suggestion yourself before it's confirmed for you


def auto_confirm(store, proj, now=None):
    """Confirm high-confidence suggestions older than a day (Settings: confirm confident suggestions)."""
    now = now or datetime.now()
    n = 0
    for t in store.items(proj, "timeline"):
        if (t["auto"] or t.get("kind") != "work" or t.get("activity_by") != "auto" or (t.get("history") or "").strip()
                or "(high confidence)" not in (t.get("activity_why") or "") or t.get("split_offer")):
            continue
        win = activity.entry_window(t)
        ended = win[1] if win else datetime.fromisoformat(t["date"] + "T23:59:00")
        if now - ended < AUTO_CONFIRM_AFTER:
            continue
        store.save_item(proj, "timeline", {"history": f"{now:%Y-%m-%d %H:%M} by Research Tracker: confirmed "
                                                      f"automatically ({t['activity']}, high confidence)"}, existing=t)
        n += 1
    return n


def auto_confirm_all(store, now=None):
    return sum(auto_confirm(store, p, now) for p in store.projects() if p["writable"])
