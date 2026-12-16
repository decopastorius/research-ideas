"""What Research Tracker learns from your corrections, so its activity suggestions fit how you work.

Each time you change a suggested activity, the evidence behind that entry (folders, file names, code
changes, commit words, email topics, your note) moves toward the activity you chose and away from the
one suggested; confirming a suggestion reinforces it, more gently. What's learned for a project counts
double there, so "04_code/02_* is modelling in this project" doesn't change other projects much.

It's kept in `_Research Tracker learning.json` in your first project folder, so all your devices use
it; only the main computer changes it. The app also counts how often its suggestions were kept, which
tells you when automatic confirmation (Settings) is safe to switch on.
"""
import json
import os
import threading
from datetime import datetime, timedelta

FILE = "_Research Tracker learning.json"
CORRECT = 1.5     # votes moved by a correction (for the strongest evidence of the entry)
REINFORCE = 0.4   # by a confirmation
PROJECT_WEIGHT = 2.0
_lock = threading.Lock()


def _path(store):
    return os.path.join(store.roots[0], FILE)


def _read(store):
    try:
        with open(_path(store), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, IndexError, AttributeError):
        data = {}
    data.setdefault("votes", {})
    data.setdefault("history", [])
    return data


def _write(store, data):
    from .store import write_atomic
    write_atomic(_path(store), json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))


def load(store, proj=None):
    """Learned votes {feature: {activity: n}}: everywhere, plus (counted double) this project's."""
    data = _read(store)
    votes = {}
    prefix = f"{proj['key']}|" if proj else None
    for f, acts in data["votes"].items():
        if "|" in f:
            if not prefix or not f.startswith(prefix):
                continue
            f, scale = f[len(prefix):], PROJECT_WEIGHT
        else:
            scale = 1.0
        target = votes.setdefault(f, {})
        for a, n in acts.items():
            target[a] = target.get(a, 0) + scale * n
    return votes


def learn(store, proj, entry, chosen, confirmed=False, now=None):
    """Learn from your choice for an entry whose activity was suggested. Returns the features it learned from."""
    from . import classify
    now = now or datetime.now()
    suggested = entry.get("activity") or ""
    ev = classify.evidence_with_saves(proj, entry)
    feats, labels = classify.features(entry, ev, proj)
    if not feats:
        feats, labels = {}, {}
    top = max(feats.values()) if feats else 1
    rate = REINFORCE if chosen == suggested else CORRECT
    with _lock:
        data = _read(store)
        for f, w in feats.items():
            share = w / top
            for key in (f, f"{proj['key']}|{f}"):
                v = data["votes"].setdefault(key, {})
                v[chosen] = round(v.get(chosen, 0) + rate * share, 3)
                if suggested and suggested != chosen:
                    v[suggested] = round(v.get(suggested, 0) - CORRECT * share * 0.5, 3)
        data["history"].append({"at": now.isoformat(timespec="seconds"), "project": proj["key"], "suggested": suggested,
                                "chosen": chosen, "how": "confirmed" if confirmed else "edited",
                                "why": [labels.get(f, f) for f, _ in sorted(feats.items(), key=lambda x: -x[1])[:3]]})
        data["history"] = data["history"][-500:]
        _write(store, data)
    return list(feats)


def stats(store, days=30, now=None):
    """How the suggestions fared lately: {"kept", "changed", "share_kept"}."""
    now = now or datetime.now()
    since = (now - timedelta(days=days)).isoformat()
    recent = [h for h in _read(store)["history"] if h["at"] >= since]
    kept = sum(1 for h in recent if h["suggested"] == h["chosen"])
    changed = len(recent) - kept
    return {"kept": kept, "changed": changed, "share_kept": round(kept / len(recent), 2) if recent else None}


def patterns(store, limit=40):
    """What has been learned, most decisive first: [(feature, project or "", activity, net votes)]."""
    out = []
    for f, acts in _read(store)["votes"].items():
        project, _, feature = f.rpartition("|")
        for a, n in acts.items():
            if abs(n) >= 0.5:
                out.append((feature, project, a, n))
    return sorted(out, key=lambda x: -abs(x[3]))[:limit]


def corrections(store, limit=20):
    return list(reversed(_read(store)["history"]))[:limit]


def reset(store):
    with _lock:
        _write(store, {"votes": {}, "history": []})


def describe(feature):
    """A readable form of a feature: "w:cohort" -> "the word cohort"."""
    kind, _, value = feature.partition(":")
    return {"dir": f"files in {value}", "ext": f"{value} files", "w": f"the word “{value}”",
            "topic": f"emails about {value}"}.get(kind, feature)
