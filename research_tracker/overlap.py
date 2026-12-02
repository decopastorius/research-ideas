"""Keep automatically made time entries from overlapping your own.

Entries made from emails are a guess at time spent (15 minutes at the time an email was received).
When one overlaps a time entry you recorded (timer, manual, calendar, or work logged from file
activity), the email is added to that entry's description instead and the email entry is removed:
the time was already counted. Email entries that overlap each other (different conversations at the
same time) are merged into one entry covering both. Email entries you've edited count as yours and
are never removed. Each change to one of your entries is noted in its change history.
"""
from datetime import datetime, timedelta

AUTO_SOURCES = ("email", "files", "reconstructed")  # emails; file activity (autolog.py); file history (reconstruct.py)


def _window(t):
    if not t.get("start") or not t.get("end"):
        return None
    try:
        a = datetime.fromisoformat(f"{t['date']}T{t['start']}")
        b = datetime.fromisoformat(f"{t['date']}T{t['end']}")
    except ValueError:
        return None
    return (a, b) if b > a else (a, a + timedelta(minutes=1))


def _overlap(w1, w2):
    return max(timedelta(0), min(w1[1], w2[1]) - max(w1[0], w2[0]))


def is_auto(t):
    """Made automatically and not touched by you since."""
    return t.get("source") in AUTO_SOURCES and not (t.get("history") or "").strip()


def _summary(t):
    """The absorbed entry as one line for a description: "Email 09:05: Subject (with Maria; topic Methods)"."""
    lines = (t.get("text") or "").splitlines()
    if t.get("source") in ("files", "reconstructed"):
        files = next((l for l in lines if l.startswith("Files (from file")), lines[0] if lines else "")
        return f"Work {t.get('start', '')}–{t.get('end', '')}: " + files.split("): ", 1)[-1]
    head = lines[0] if lines else "Email"
    if head.startswith("Email: "):
        head = head[len("Email: "):]
    extra = []
    for line in lines[1:]:
        if line.startswith("With: "):
            extra.append("with " + line[len("With: "):])
        elif line.startswith("Topic: "):
            extra.append("topic " + line[len("Topic: "):].split(" (")[0])
    return f"Email {t.get('start', '')}: {head}" + (f" ({'; '.join(extra)})" if extra else "")


def _note(store, proj, target, text, changes, now):
    """Save `changes` to one of your entries, noting why in its change history."""
    line = f"{now:%Y-%m-%d %H:%M} by Research Tracker: {text}"
    history = (target.get("history") or "").strip()
    history = (history + "\n" if history else "") + line
    store.save_item(proj, "timeline", {**changes, "history": history}, existing=target)
    target.update(changes, history=history)


def reconcile(store, proj, now=None):
    """Fold overlapping automatic entries into yours (and into each other). Returns the number folded."""
    now = now or datetime.now()
    work = [t for t in store.items(proj, "timeline") if not t["auto"] and t.get("kind") == "work" and _window(t)]
    autos = sorted((t for t in work if is_auto(t)), key=lambda t: (t["date"], t["start"], t["id"]))
    mine = [t for t in work if not is_auto(t)]
    folded = 0
    # 1. Into your own entries: the one it overlaps most.
    remaining = []
    for a in autos:
        wa = _window(a)
        best = max(((_overlap(wa, _window(m)), m) for m in mine if m["date"] == a["date"]),
                   key=lambda x: x[0], default=(timedelta(0), None))
        if best[0] > timedelta(0) and a.get("source") in ("files", "reconstructed"):
            store.delete_item(a)  # your entry covers it: autolog lists the files in your entry instead
            folded += 1
        elif best[0] > timedelta(0):
            target = best[1]
            line = "- " + _summary(a)
            text = (target.get("text") or "").rstrip()
            if line not in text.splitlines():
                text = text + ("\n" if text else "") + line
                _note(store, proj, target, f"added {_summary(a)}", {"text": text}, now)
            store.delete_item(a)
            folded += 1
        else:
            remaining.append(a)
    # 2. Automatic entries that overlap each other: one entry covering both.
    merged = []
    for a in remaining:
        wa = _window(a)
        host = next((m for m in merged if m["date"] == a["date"] and _overlap(_window(m), wa) > timedelta(0)), None)
        if not host:
            merged.append(a)
            continue
        wh = _window(host)
        start, end = min(wh[0], wa[0]), max(wh[1], wa[1])
        text = (host.get("text") or "").rstrip() + "\n- " + _summary(a)
        hours = round((end - start).total_seconds() / 3600, 2)
        changes = {"text": text, "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "hours": hours}
        store.save_item(proj, "timeline", changes, existing=host)  # still automatic: no history line
        host.update(changes)
        store.delete_item(a)
        folded += 1
    return folded


def reconcile_all(store, now=None):
    n = 0
    for proj in store.projects():
        if proj["writable"]:
            try:
                n += reconcile(store, proj, now)
            except OSError:
                continue
    return n
