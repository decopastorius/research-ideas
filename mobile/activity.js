// File activity recorded by the desktop app (research_tracker/activity.py): matching work sessions
// to time entries, and finding work with no time entry. Keep in step with the Python version.

const TOLERANCE_MINUTES = 15;
const PROMPT_AFTER_MINUTES = 30;
const PROMPT_DAYS = 14;
const MIN = 60000;

const at = (iso) => new Date(iso); // "2026-11-20T09:05:00" is read as local time
const pad = (n) => String(n).padStart(2, "0");
const hhmm = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

export function entryWindow(e) {
  if (!e.start) return null;
  const start = at(`${e.date}T${e.start}:00`);
  if (isNaN(start)) return null;
  let end = e.end ? at(`${e.date}T${e.end}:00`) : e.hours ? new Date(+start + Math.round(e.hours * 60) * MIN) : start;
  if (isNaN(end) || end < start) end = start;
  return [start, end];
}

export function evidenceFor(entry, sessions) {
  const win = entryWindow(entry);
  if (!win) return { files: [], commits: [] };
  const lo = +win[0] - TOLERANCE_MINUTES * MIN, hi = +win[1] + TOLERANCE_MINUTES * MIN;
  const files = new Map(), commits = [];
  for (const s of sessions) {
    for (const f of s.files) if (+at(f.t) >= lo && +at(f.t) <= hi) files.set(f.path, f.t);
    for (const c of s.commits) if (+at(c.t) >= lo && +at(c.t) <= hi) commits.push(c);
  }
  return { files: [...files].map(([path, t]) => ({ path, t })).sort((a, b) => (a.t < b.t ? -1 : 1)), commits };
}

export function covered(session, entries) {
  const sLo = +at(session.start), sHi = +at(session.end);
  for (const e of entries) {
    if (e.auto || e.kind !== "work") continue;
    const win = entryWindow(e);
    if (!win) { if (e.date === session.date) return true; continue; }
    if (+win[0] - TOLERANCE_MINUTES * MIN <= sHi && sLo <= +win[1] + TOLERANCE_MINUTES * MIN) return true;
  }
  return false;
}

export function unlogged(sessions, entries, dismissed, now = new Date()) {
  const since = +now - PROMPT_DAYS * 864e5;
  return sessions.filter((s) => +at(s.end) >= since && +at(s.end) <= +now - PROMPT_AFTER_MINUTES * MIN
    && !dismissed.has(s.id) && !covered(s, entries));
}

export function suggestedTimes(s) {
  const lo = at(s.start), hi = at(s.end);
  lo.setMinutes(lo.getMinutes() - (lo.getMinutes() % 15), 0, 0);
  hi.setSeconds(0, 0);
  hi.setMinutes(hi.getMinutes() + ((15 - (hi.getMinutes() % 15)) % 15));
  let end = hi <= lo ? new Date(+lo + 15 * MIN) : hi;
  if (end.toDateString() !== lo.toDateString()) end = new Date(lo.getFullYear(), lo.getMonth(), lo.getDate(), 23, 59);
  return [hhmm(lo), hhmm(end)];
}

export function describe(s, n = 4) {
  const all = s.files.map((f) => f.path.split("/").pop());
  const msgs = s.commits.map((c) => c.msg);
  const parts = [];
  const read = all.filter((x) => /\.pdf$/i.test(x)), names = all.filter((x) => !/\.pdf$/i.test(x));
  if (read.length) parts.push("Read " + read.slice(0, n).join(", ") + (read.length > n ? ` (+${read.length - n} more)` : ""));
  if (names.length) parts.push("Worked on " + names.slice(0, n).join(", ") + (names.length > n ? ` (+${names.length - n} more)` : ""));
  if (msgs.length) parts.push("commits: " + msgs.slice(0, 3).join("; "));
  return parts.join("; ") || "Work";
}
