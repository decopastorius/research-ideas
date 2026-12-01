/**
 * Research Tracker connector for Gmail and Google Calendar.
 *
 * Paste this whole file into a new project at https://script.google.com (Research Tracker's
 * Settings page shows it with your KEY already filled in), then Deploy > New deployment >
 * Web app, "Execute as: Me", "Who has access: Anyone", and paste the web app URL into Settings.
 *
 * It runs in your own Google account and does two things when the Research Tracker app asks:
 *  - mail: finds emails you forwarded to you+<project folder name>@gmail.com in the last 30 days,
 *    returns only their date, subject and people (from the forwarded email's header lines; the
 *    message text is never sent), and files them under the label "Research Tracker";
 *  - calendar: makes the "SR&ED time" calendar match the time entries the app sends.
 * Requests without the right KEY are refused.
 */
const KEY = "PASTE-KEY-HERE";
const LABEL = "Research Tracker";
const DAYS = 30;

function doGet(e) { return handle(e, null); }
function doPost(e) { return handle(e, JSON.parse((e.postData && e.postData.contents) || "{}")); }

function handle(e, body) {
  const p = (e && e.parameter) || {};
  if (!KEY || KEY === "PASTE-KEY-HERE" || p.key !== KEY) return json({ error: "wrong key" });
  try {
    if (p.action === "hello") return json({ ok: true, address: me() });
    if (p.action === "mail") return json(mail((p.projects || "").split(",").filter(String)));
    if (p.action === "calendar" && body) return json(calendar(body));
    return json({ error: "unknown action" });
  } catch (err) {
    return json({ error: String(err && err.message || err) });
  }
}

function json(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function me() { return Session.getEffectiveUser().getEmail(); }

function plus(address, project) {
  const at = address.indexOf("@");
  return address.slice(0, at) + "+" + project + address.slice(at);
}

// ------------------------------------------------------------------------------------------ mail

function mail(projects) {
  const address = me();
  const label = GmailApp.getUserLabelByName(LABEL) || GmailApp.createLabel(LABEL);
  const out = [];
  projects.forEach(function (project) {
    const threads = GmailApp.search('deliveredto:"' + plus(address, project) + '" newer_than:' + DAYS + "d", 0, 200);
    threads.forEach(function (thread) {
      thread.getMessages().forEach(function (m) {
        const delivered = (m.getHeader("Delivered-To") || "") + " " + m.getTo() + " " + m.getCc();
        if (delivered.toLowerCase().indexOf(plus(address, project).toLowerCase()) < 0) return;
        const original = forwardedHeader(m.getPlainBody());
        out.push({
          id: m.getId(), project: project, forwarded_at: m.getDate().toISOString(),
          message_id: m.getHeader("Message-ID") || "",
          subject: original.subject || stripForward(m.getSubject()),
          from: original.from || m.getFrom(), to: original.to || "", cc: original.cc || "",
          date: original.date || "",
        });
      });
      thread.addLabel(label);
      thread.moveToArchive();
    });
  });
  return { address: address, messages: out };
}

function stripForward(subject) {
  return String(subject || "").replace(/^\s*((fw|fwd|enc|tr|wg)\s*:\s*)+/i, "");
}

// The header lines of the forwarded email ("From: ... Sent: ... To: ... Subject: ..."), never the text.
function forwardedHeader(body) {
  const lines = String(body || "").split(/\r?\n/).slice(0, 80);
  const out = {};
  const names = { from: /^\**\s*(from|de|von)\s*:\**\s*(.*)$/i, date: /^\**\s*(sent|date|enviado|data|gesendet)\s*:\**\s*(.*)$/i,
    to: /^\**\s*(to|para|an)\s*:\**\s*(.*)$/i, cc: /^\**\s*(cc)\s*:\**\s*(.*)$/i, subject: /^\**\s*(subject|assunto|betreff)\s*:\**\s*(.*)$/i };
  let started = false;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    let matched = false;
    for (const k in names) {
      const m = line.match(names[k]);
      if (m && (started || k === "from")) {
        if (!(k in out)) out[k] = m[2].trim();
        started = true;
        matched = true;
        break;
      }
    }
    if (started && !matched && line === "" && out.subject) break;
  }
  return out;
}

// ------------------------------------------------------------------------------------------ calendar

// body: {name, since: "YYYY-MM-DD", until: "YYYY-MM-DD", events: [{id, title, description, start, end, all_day}]}
// start/end: ISO times in UTC (or dates for all-day events). Events this connector made between since and
// until that aren't in the list are deleted; the others are created or updated.
function calendar(body) {
  const name = body.name || "SR&ED time";
  const cal = (CalendarApp.getCalendarsByName(name)[0]) || CalendarApp.createCalendar(name);
  const since = new Date(body.since + "T00:00:00Z"), until = new Date(body.until + "T00:00:00Z");
  until.setUTCDate(until.getUTCDate() + 2);
  since.setUTCDate(since.getUTCDate() - 1);
  const existing = {};
  cal.getEvents(since, until).forEach(function (ev) {
    const id = ev.getTag("rtid");
    if (id) existing[id] = ev;
  });
  let created = 0, updated = 0, deleted = 0;
  const wanted = {};
  (body.events || []).forEach(function (e) {
    wanted[e.id] = true;
    let ev = existing[e.id];
    if (ev && !!ev.isAllDayEvent() !== !!e.all_day) { ev.deleteEvent(); ev = null; }
    if (!ev) {
      ev = e.all_day ? cal.createAllDayEvent(e.title, new Date(e.start + "T00:00:00"), { description: e.description })
                     : cal.createEvent(e.title, new Date(e.start), new Date(e.end), { description: e.description });
      ev.setTag("rtid", e.id);
      ev.setTransparency(CalendarApp.EventTransparency.TRANSPARENT);
      created++;
      return;
    }
    if (ev.getTitle() !== e.title) ev.setTitle(e.title);
    if (ev.getDescription() !== e.description) ev.setDescription(e.description);
    if (!e.all_day && (ev.getStartTime().getTime() !== new Date(e.start).getTime() || ev.getEndTime().getTime() !== new Date(e.end).getTime())) {
      ev.setTime(new Date(e.start), new Date(e.end));
    }
    updated++;
  });
  Object.keys(existing).forEach(function (id) {
    if (!wanted[id]) { existing[id].deleteEvent(); deleted++; }
  });
  return { ok: true, calendar: name, created: created, updated: updated, deleted: deleted };
}

if (typeof module !== "undefined") module.exports = { forwardedHeader: forwardedHeader, stripForward: stripForward, plus: plus };
