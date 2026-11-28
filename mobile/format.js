// File format shared with the desktop app (research_tracker/store.py and inbox.py).
// Keep these functions in step with their Python counterparts.
import { SCHEMA } from "./schema.js";

// Dropbox names conflicts "file (Jo's conflicted copy 2026-11-27).md" or "file (Case Conflict).md".
export const CONFLICT_RE = /\((?:[^()]*conflicted copy[^()]*|case conflict(?: \d+)?)\)/i;
const pad = (n, w = 2) => String(n).padStart(w, "0");

export function todayIso(d = new Date()) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function nowIso(d = new Date()) {
  return `${todayIso(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function newId(d = new Date()) {
  const rand = crypto.getRandomValues(new Uint8Array(2));
  const hex = Array.from(rand, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}-${hex}`;
}

export function slugify(text, maxlen = 40) {
  let s = String(text || "").normalize("NFKD").replace(/[^\x00-\x7f]/g, "");
  s = s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return s.slice(0, maxlen).replace(/-+$/, "");
}

export const oneLine = (v) => String(v).replace(/\s*\n\s*/g, " ").trim();
export const bodyFields = (ent) => ent.fields.filter((f) => f.type === "textarea");

export function parseDoc(text, fields) {
  text = text.replace(/\r\n/g, "\n").replace(/^﻿/, "");
  const meta = {};
  let body = text;
  const lines = text.split("\n");
  if (lines.length && lines[0].trim() === "---") {
    const end = lines.findIndex((l, i) => i > 0 && l.trim() === "---");
    if (end > 0) {
      for (const line of lines.slice(1, end)) {
        const i = line.indexOf(":");
        if (i >= 0) meta[line.slice(0, i).trim()] = line.slice(i + 1).trim();
      }
      body = lines.slice(end + 1).join("\n");
    }
  }
  const lookup = {};
  for (const f of fields) {
    lookup[f.label.toLowerCase()] = f.name;
    lookup[f.name.toLowerCase()] = f.name;
  }
  const sections = {};
  let current = null, buf = [];
  for (const line of body.split("\n")) {
    const m = /^##\s+(.+?)\s*$/.exec(line);
    if (m && lookup[m[1].toLowerCase()]) {
      if (current) sections[current] = buf.join("\n").trim();
      current = lookup[m[1].toLowerCase()];
      buf = [];
    } else if (current) buf.push(line);
  }
  if (current) sections[current] = buf.join("\n").trim();
  return { meta, sections };
}

export function renderDoc(meta, fields, values) {
  const out = ["---", ...Object.entries(meta).map(([k, v]) => `${k}: ${oneLine(v ?? "")}`), "---"];
  for (const f of fields) {
    const text = String(values[f.name] || "").trim();
    if (text) out.push("", `## ${f.label}`, text);
  }
  return out.join("\n") + "\n";
}

export function decode(meta, sections, ent) {
  const item = { id: meta.id || "", created: meta.created || "", updated: meta.updated || "" };
  for (const f of ent.fields) {
    const v = meta[f.name] || "";
    if (f.type === "textarea") item[f.name] = sections[f.name] || "";
    else if (f.type === "checkbox") item[f.name] = ["yes", "true", "1", "x"].includes(v.toLowerCase());
    else if (f.type === "number") item[f.name] = v && !isNaN(parseFloat(v)) ? parseFloat(v) : null;
    else item[f.name] = v;
  }
  return item;
}

export function encodeMeta(existing, values, ent) {
  const meta = { ...existing };
  for (const f of ent.fields) {
    if (f.type === "textarea" || !(f.name in values)) continue;
    let v = values[f.name];
    if (f.type === "checkbox") v = v ? "yes" : "no";
    else if (v === null || v === undefined) v = "";
    else if (f.type === "number") v = String(Number(v));
    meta[f.name] = v;
  }
  return meta;
}

// Same ordering rules as entities.make_sort.
export function sortItems(items, spec) {
  if (!spec) return items;
  const f = spec.field;
  const by = (key, desc = false) => (a, b) => {
    const x = key(a), y = key(b);
    const c = x < y ? -1 : x > y ? 1 : 0;
    return desc ? -c : c;
  };
  const tuple = (...vals) => vals.map((v) => (typeof v === "boolean" ? (v ? "1" : "0") : v)).join("\u0000");
  let out = [...items];
  if (spec.type === "dated") {
    out.sort(by((i) => tuple(i[f] || "", i.created || "", i.id || ""), true));
  } else if (spec.type === "due") {
    out.sort(by((i) => i.created || ""));
    out.sort(by((i) => tuple(!i[f], i[f] || "")));
    if (spec.first) out.sort(by((i) => (i[spec.first] ? 1 : 0)));
  } else if (spec.type === "ranked") {
    const rank = (v) => { const n = spec.order.indexOf(v); return n < 0 ? spec.order.length : n; };
    out.sort(by((i) => i.created || "", true));
    out.sort(by((i) => rank(i[f])));
  } else if (spec.type === "alpha") {
    out.sort(by((i) => (i[f] || "").toLowerCase()));
  }
  return out;
}

// ---- inbox notes (inbox.py)

const PREFIXES = SCHEMA.inbox.prefixes;
const PREFIX_RE = new RegExp(
  "^\\s*(" + Object.keys(PREFIXES).sort((a, b) => b.length - a.length).join("|") + ")\\s*:\\s*(.*)$", "i");
const DOI_RE = /\b(10\.\d{4,9}\/[^\s"<>]+[^\s"<>.,;)])/;

export function parseNote(text, fallbackTitle = "") {
  const lines = text.replace(/\r\n/g, "\n").replace(/^﻿/, "").split("\n");
  while (lines.length && !lines[0].trim()) lines.shift();
  let first = lines.length ? lines.shift().trim().replace(/^#+/, "").trim() : "";
  let dest = null, extra = {};
  const m = PREFIX_RE.exec(first);
  if (m) {
    ({ dest, extra } = PREFIXES[m[1].toLowerCase()]);
    extra = { ...extra };
    first = m[2].trim();
  }
  let body = lines.join("\n").trim();
  if (!first && body) {
    const i = body.indexOf("\n");
    first = (i < 0 ? body : body.slice(0, i)).trim();
    body = i < 0 ? "" : body.slice(i + 1).trim();
  }
  const doi = DOI_RE.exec(first + " " + body);
  return { title: first || fallbackTitle, body, dest, extra, doi: doi ? doi[1] : "" };
}

export function prefill(note, dest) {
  const { title, body } = note;
  if (dest === "project") return { title, summary: body };
  const v = note.dest === dest ? { ...note.extra } : {};
  if (dest === "actions") v.text = title + (body ? `: ${body}` : "");
  else if (dest === "papers") { v.title = note.doi && title.trim() === note.doi ? "" : title; v.doi = note.doi; }
  else if (dest === "discussions") Object.assign(v, { topic: title, date: note.date || todayIso() });
  else if (dest === "hypotheses") v.statement = title;
  else if (dest === "datasets" || dest === "collaborators") v.name = title;
  else v[dest === "analyses" ? "title" : "name"] = title;
  const bf = SCHEMA.inbox.body_field[dest];
  if (bf && body) v[bf] = body;
  return v;
}
