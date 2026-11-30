// Your logged time as a calendar for Outlook. Port of research_tracker/timecal.py:
// the output must stay byte-identical (a test compares them), so both apps can write the file.

export const FEED = "_Time tracking.ics";
const UID_PREFIX = "rt-";
const WINDOW_DAYS = 366;

const esc = (t) => String(t).replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,")
  .replace(/\r\n/g, "\\n").replace(/\n/g, "\\n");

function fold(line) {
  const enc = new TextEncoder();
  const out = [];
  let cur = "";
  for (const ch of line) {
    if (enc.encode(cur + ch).length > (out.length ? 74 : 75)) { out.push(cur); cur = ch; } else cur += ch;
  }
  out.push(cur);
  return out.join("\r\n ");
}

// Wall-clock time on this device -> UTC as calendars expect ("20261128T181521Z"); same as _utc in timecal.py.
function utc(localIso) {
  const t = new Date(localIso.slice(0, 19)); // no zone given: read as local time
  return `${t.getUTCFullYear()}${pad(t.getUTCMonth() + 1)}${pad(t.getUTCDate())}T${pad(t.getUTCHours())}${
    pad(t.getUTCMinutes())}${pad(t.getUTCSeconds())}Z`;
}
const fmtHours = (h) => h.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
const pad = (n) => String(n).padStart(2, "0");

function addMinutes(day, hhmm, minutes) {
  const [y, m, d] = day.split("-").map(Number);
  const [hh, mi] = hhmm.split(":").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d, hh, mi) + minutes * 60000);
  return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}T${pad(t.getUTCHours())}:${pad(t.getUTCMinutes())}:00`;
}

function nextDay(day) {
  const [y, m, d] = day.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + 1));
  return `${t.getUTCFullYear()}${pad(t.getUTCMonth() + 1)}${pad(t.getUTCDate())}`;
}

export function eventLines(entry, projectTitle) {
  const hours = entry.hours;
  const activity = entry.activity || "Work";
  const summary = `${projectTitle}: ${activity}` + (hours ? ` (${fmtHours(hours)} h)` : "");
  const lines = ["BEGIN:VEVENT", `UID:${UID_PREFIX}${entry.id}@research-tracker`,
    `DTSTAMP:${utc(entry.created || entry.date + "T00:00:00")}`];
  const { start, end } = entry;
  if (start) {
    const startIso = `${entry.date}T${start}:00`;
    let endIso = end ? `${entry.date}T${end}:00` : "";
    if (endIso <= startIso) endIso = addMinutes(entry.date, start, Math.max(1, Math.round((hours || 0) * 60)));
    lines.push(`DTSTART:${utc(startIso)}`, `DTEND:${utc(endIso)}`);
  } else {
    lines.push(`DTSTART;VALUE=DATE:${entry.date.replace(/-/g, "")}`, `DTEND;VALUE=DATE:${nextDay(entry.date)}`);
  }
  const desc = (entry.text || "") + `\nLogged in Research Tracker (${entry.source || "manual"})`;
  lines.push(`SUMMARY:${esc(summary)}`, `DESCRIPTION:${esc(desc)}`, "CATEGORIES:Research Tracker",
    "TRANSP:TRANSPARENT", "END:VEVENT");
  return lines;
}

export function sinceDate(today = new Date()) {
  const t = new Date(today.getFullYear(), today.getMonth(), today.getDate() - WINDOW_DAYS);
  return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`;
}

// items: [[entry, projectTitle], ...] already filtered to the window
export function calendar(items, name = "Research Tracker time") {
  const sorted = [...items].sort(([a], [b]) => {
    const ka = [a.date, a.start || "", a.id], kb = [b.date, b.start || "", b.id];
    for (let i = 0; i < 3; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
    return 0;
  });
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Research Tracker//Time entries//EN", "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH", `X-WR-CALNAME:${esc(name)}`, "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"];
  for (const [entry, title] of sorted) lines.push(...eventLines(entry, title));
  lines.push("END:VCALENDAR");
  return lines.map(fold).join("\r\n") + "\r\n";
}
