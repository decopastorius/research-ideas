// Projects stored as Markdown files in Dropbox (same layout as the desktop app),
// with a local cache so the app opens instantly and works offline.
import { SCHEMA } from "./schema.js";
import { ApiError, OfflineError } from "./dropbox.js";
import { FEED, calendar, sinceDate } from "./timecal.js";
import {
  CONFLICT_RE, bodyFields, decode, encodeMeta, newId, nowIso, parseDoc, parseNote, renderDoc, slugify,
  sortItems, todayIso,
} from "./format.js";

const PROJECT_FILE = "project.md";
const MANAGED_DIRS = new Set([...SCHEMA.section_order, "timeline", SCHEMA.inbox.folder.toLowerCase(), "sr&ed", "correspondence", "activity"]);
const INBOX = SCHEMA.inbox.folder.toLowerCase();
const NOTE_EXT = /\.(txt|md)$/i;
// Project template: same rules as research_tracker/template.py.
export const TEMPLATE_DIR = "_Project template";
// Same rule as sred.folder(): your own SR&ED folder, where the app keeps its documents in GENERATED_SRED.
const OWN_SRED_DIR = /^[\d_ .-]*sr&?ed(?![a-z])/i;
const GENERATED_SRED = "Research Tracker";
const TEMPLATE_ABOUT = "_about this template.md";
const TEMPLATE_SKIP = new Set([".keep", ".ds_store", "thumbs.db", "desktop.ini"]);
const TEMPLATE_TEXT = /\.(md|txt|link)$/i; // .link: the desktop app turns it into a link
export const fillTemplate = (text, values) =>
  Object.entries(values).reduce((t, [k, v]) => t.split(`{{${k}}}`).join(v), text);

export class ConflictError extends Error {}
export class ReadOnlyError extends Error {}

// ---- tiny IndexedDB key-value store

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open("research-tracker", 1);
    req.onupgradeneeded = () => req.result.createObjectStore("kv");
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

class KV {
  async init() { try { this.db = await openDb(); } catch { this.db = null; this.mem = new Map(); } }
  _tx(mode) { return this.db.transaction("kv", mode).objectStore("kv"); }
  get(key) {
    if (!this.db) return Promise.resolve(this.mem.get(key));
    return new Promise((res) => { const r = this._tx("readonly").get(key); r.onsuccess = () => res(r.result); r.onerror = () => res(undefined); });
  }
  set(key, value) {
    if (!this.db) { this.mem.set(key, value); return Promise.resolve(); }
    return new Promise((res) => { const r = this._tx("readwrite").put(value, key); r.onsuccess = r.onerror = () => res(); });
  }
  del(key) {
    if (!this.db) { this.mem.delete(key); return Promise.resolve(); }
    return new Promise((res) => { const r = this._tx("readwrite").delete(key); r.onsuccess = r.onerror = () => res(); });
  }
  clear() {
    if (!this.db) { this.mem.clear(); return Promise.resolve(); }
    return new Promise((res) => { const r = this._tx("readwrite").clear(); r.onsuccess = r.onerror = () => res(); });
  }
}

async function pool(items, worker, size = 6) {
  const out = new Array(items.length);
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(size, items.length) }, async () => {
    while (next < items.length) { const i = next++; out[i] = await worker(items[i], i); }
  }));
  return out;
}

const normRoot = (r) => "/" + String(r || "").trim().replace(/^\/+|\/+$/g, "");
const parent = (p) => p.slice(0, p.lastIndexOf("/"));
const basename = (p) => p.slice(p.lastIndexOf("/") + 1);

export function entityFor(key) {
  return key === "timeline" ? SCHEMA.timeline : SCHEMA.entities[key];
}

export class Repo {
  constructor(dbx, settings, onChange = () => {}) {
    this.dbx = dbx;
    this.roots = (settings.roots || []).map(normRoot).filter((r) => r !== "/");
    this.user = settings.name || "";
    this.onChange = onChange;
    this.onProgress = () => {};
    this.kv = new KV();
    this.entries = new Map(); // path_lower -> {path, rev, modified, folder}
    this.outbox = [];
    this.offline = false;
    this.syncing = false;
    this.warnings = [];
    this.missingRoots = [];
    this.lastSync = null;
  }

  async init() {
    await this.kv.init();
    const idx = (await this.kv.get("index")) || {};
    if (JSON.stringify(idx.roots || []) === JSON.stringify(this.roots)) {
      this.entries = new Map(idx.entries || []);
      this.lastSync = idx.lastSync || null;
    }
    this.outbox = (await this.kv.get("outbox")) || [];
  }

  get pending() { return this.outbox.length; }

  async _saveIndex() {
    await this.kv.set("index", { roots: this.roots, entries: [...this.entries], lastSync: this.lastSync });
  }
  async _saveOutbox() { await this.kv.set("outbox", this.outbox); }

  _changed() { try { this.onChange(this); } catch { /* UI not ready */ } }

  // ---- sync with Dropbox

  async sync() {
    if (this.syncing) return this._syncPromise;
    this.syncing = true;
    this._changed();
    this._syncPromise = (async () => {
      try {
        await this._flushOutbox();
        const fresh = await this._listManaged();
        // Keep local changes that haven't reached Dropbox yet.
        for (const op of this.outbox) {
          const lower = op.path.toLowerCase();
          if (op.op === "delete") fresh.delete(lower);
          else fresh.set(lower, { ...(this.entries.get(lower) || {}), path: op.path, rev: op.localRev, modified: "" });
        }
        this.entries = fresh;
        this.offline = false;
        this.lastSync = new Date().toISOString();
        await this._saveIndex();
      } catch (e) {
        if (e instanceof OfflineError) this.offline = true;
        else throw e;
      } finally {
        this.syncing = false;
        this._changed();
      }
    })();
    return this._syncPromise;
  }

  // List only what the app uses: each project folder's top level and the folders the app
  // manages inside it (sections, timeline, Inbox, SR&ED). Your own files deeper inside old
  // projects (data, PDFs...) are never listed, which keeps syncing fast for big folders.
  async _listManaged() {
    const fresh = new Map();
    const add = (entries) => {
      for (const e of entries) {
        fresh.set(e.path_lower, { path: e.path_display, rev: e.rev || null, modified: e.server_modified || "", folder: e[".tag"] === "folder" });
      }
    };
    this.missingRoots = [];
    const folders = [];
    for (const root of this.roots) {
      try {
        const top = await this.dbx.listEntries(root);
        add(top);
        folders.push(...top.filter((e) => e[".tag"] === "folder"));
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) { this.missingRoots.push(root); this.missingReason = e.summary; continue; }
        throw e;
      }
    }
    let done = 0;
    this.onProgress(0, folders.length);
    await pool(folders, async (f) => {
      const inner = await this.dbx.listEntries(f.path_display);
      add(inner);
      if (inner.some((e) => e[".tag"] === "file" && e.name.toLowerCase() === PROJECT_FILE)) {
        for (const sub of inner.filter((e) => e[".tag"] === "folder" && MANAGED_DIRS.has(e.name.toLowerCase()))) {
          add(await this.dbx.listAll(sub.path_display));
        }
        // Generated SR&ED documents inside your own SR&ED folder (e.g. 07_SRED_documentation/Research Tracker)
        for (const own of inner.filter((e) => e[".tag"] === "folder" && e.name.toLowerCase() !== "sr&ed" && OWN_SRED_DIR.test(e.name))) {
          const gen = (await this.dbx.listEntries(own.path_display))
            .find((e) => e[".tag"] === "folder" && e.name.toLowerCase() === GENERATED_SRED.toLowerCase());
          if (gen) { add([gen]); add(await this.dbx.listAll(gen.path_display)); }
        }
      }
      this.onProgress(++done, folders.length);
    }, 4);
    return fresh;
  }

  async _flushOutbox() {
    const realRev = {};
    while (this.outbox.length) {
      const op = this.outbox[0];
      const lower = op.path.toLowerCase();
      try {
        if (op.op === "delete") {
          try { await this.dbx.remove(op.path); } catch (e) {
            if (!(e instanceof ApiError && /not_found/.test(e.summary))) throw e;
          }
        } else {
          let mode = op.mode;
          if (mode !== "add" && mode.rev && mode.rev.startsWith("local")) {
            mode = realRev[lower] ? { rev: realRev[lower] } : "add";
          }
          let res;
          try {
            res = await this.dbx.upload(op.path, op.text, mode);
          } catch (e) {
            if (!(e instanceof ApiError && e.status === 409)) throw e;
            if (/no_write_permission/.test(e.summary)) {
              this.warnings.push(`Couldn't save ${basename(op.path)}: the folder is view-only for you.`);
              res = null;
            } else {
              // Someone else changed it while we were offline: keep both versions,
              // named the way Dropbox names conflicts so the desktop app flags it.
              const copy = op.path.replace(/\.md$/i, ` (phone conflicted copy ${todayIso()}).md`);
              res = await this.dbx.upload(copy, op.text, "add");
              this.warnings.push(`${basename(op.path)} was also changed elsewhere; your version was saved as a conflicted copy.`);
            }
          }
          if (res) {
            realRev[lower] = res.rev;
            const cached = await this.kv.get("f:" + lower);
            if (cached && cached.rev === op.localRev) await this.kv.set("f:" + lower, { rev: res.rev, text: cached.text });
            const ent = this.entries.get(lower);
            if (ent && ent.rev === op.localRev) ent.rev = res.rev;
          }
        }
      } catch (e) {
        if (e instanceof OfflineError) throw e;
        this.warnings.push(`Couldn't sync ${basename(op.path)}: ${e.message}`);
      }
      this.outbox.shift();
      await this._saveOutbox();
      this._changed();
    }
  }

  // ---- low-level file access

  async read(lower) {
    const ent = this.entries.get(lower);
    const cached = await this.kv.get("f:" + lower);
    if (cached && ent && cached.rev === ent.rev) return cached.text;
    if (!ent) return cached ? cached.text : null;
    try {
      const text = await this.dbx.download(ent.path);
      await this.kv.set("f:" + lower, { rev: ent.rev, text });
      return text;
    } catch (e) {
      if (e instanceof OfflineError) { this.offline = true; return cached ? cached.text : null; }
      if (e instanceof ApiError && e.status === 409) return null; // deleted meanwhile
      throw e;
    }
  }

  async _write(path, text, mode) {
    const lower = path.toLowerCase();
    const localRev = `local-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
    const prev = this.entries.get(lower);
    this.entries.set(lower, { ...(prev || {}), path, rev: localRev, modified: new Date().toISOString(), folder: false });
    await this.kv.set("f:" + lower, { rev: localRev, text });
    const queue = async () => {
      this.outbox.push({ op: "upload", path, text, mode, localRev });
      await this._saveOutbox();
      this.offline = true;
    };
    if (this.outbox.length) await queue(); // keep changes in order behind earlier offline ones
    else {
      try {
        const res = await this.dbx.upload(path, text, mode);
        this.entries.get(lower).rev = res.rev;
        await this.kv.set("f:" + lower, { rev: res.rev, text });
      } catch (e) {
        if (e instanceof OfflineError) await queue();
        else {
          // Undo the local change.
          if (prev) this.entries.set(lower, prev); else this.entries.delete(lower);
          await this.kv.del("f:" + lower);
          if (e instanceof ApiError && /no_write_permission/.test(e.summary)) {
            throw new ReadOnlyError("This project is view-only for you in Dropbox.");
          }
          if (e instanceof ApiError && e.status === 409 && mode !== "add") {
            throw new ConflictError("Someone changed this while you were editing. Your edit wasn't saved; the latest version is shown.");
          }
          throw e;
        }
      }
    }
    await this._saveIndex();
    this._changed();
  }

  async _delete(path) {
    const lower = path.toLowerCase();
    this.entries.delete(lower);
    await this.kv.del("f:" + lower);
    const queue = async () => { this.outbox.push({ op: "delete", path }); await this._saveOutbox(); this.offline = true; };
    if (this.outbox.length) await queue();
    else {
      try { await this.dbx.remove(path); } catch (e) {
        if (e instanceof OfflineError) await queue();
        else if (e instanceof ApiError && /no_write_permission/.test(e.summary)) throw new ReadOnlyError("This project is view-only for you in Dropbox.");
        else if (!(e instanceof ApiError && /not_found/.test(e.summary))) throw e;
      }
    }
    await this._saveIndex();
    this._changed();
  }

  // ---- projects

  projectRefs() {
    const seen = new Map();
    for (const root of this.roots) {
      const r = root.toLowerCase();
      for (const [lower, ent] of this.entries) {
        if (!lower.startsWith(r + "/") || !lower.endsWith("/" + PROJECT_FILE)) continue;
        const rest = lower.slice(r.length + 1).split("/");
        if (rest.length !== 2 || rest[0].startsWith(".")) continue;
        const dir = parent(ent.path);
        const key = basename(dir);
        if (!seen.has(key.toLowerCase())) seen.set(key.toLowerCase(), { key, root, dir, dirLower: parent(lower), file: lower });
      }
    }
    return [...seen.values()];
  }

  async projects() {
    const refs = this.projectRefs();
    const out = await pool(refs, (ref) => this._loadProject(ref));
    return out.filter(Boolean);
  }

  async project(key) {
    const ref = this.projectRefs().find((p) => p.key.toLowerCase() === String(key).toLowerCase());
    return ref ? this._loadProject(ref) : null;
  }

  async _loadProject(ref) {
    const text = await this.read(ref.file);
    if (text === null) return null;
    const { meta, sections } = parseDoc(text, SCHEMA.project_fields);
    const status = SCHEMA.project_statuses.includes(meta.status) ? meta.status : "seed";
    let updated = "";
    for (const [lower, ent] of this.entries) {
      if (lower.startsWith(ref.dirLower + "/") && ent.modified > updated && !basename(lower).startsWith("_")) updated = ent.modified;
    }
    const body = Object.fromEntries(SCHEMA.project_fields.map((f) => [f.name, sections[f.name] || ""]));
    const sred = ["yes", "true", "1"].includes(String(meta.sred || "").toLowerCase());
    const created = meta.created || "";
    // started: when the project began (you can set it earlier); created: when it was added to the app.
    return { ...ref, ...body, meta, title: meta.title || ref.key, status, tags: meta.tags || "", sred, updated,
      created, started: (meta.started || created).slice(0, 10) };
  }

  async createProject({ title, summary = "", status = "seed", tags = "" }) {
    const root = this.roots[0];
    const base = slugify(title) || "project";
    const taken = (k) => [...this.entries.keys()].some((l) => l === `${root}/${k}`.toLowerCase() || l.startsWith(`${root}/${k}/`.toLowerCase()));
    let key = base, n = 2;
    while (taken(key)) key = `${base}-${n++}`;
    const meta = { title, status, tags, created: nowIso() };
    await this._write(`${root}/${key}/${PROJECT_FILE}`, renderDoc(meta, SCHEMA.project_fields, { summary }), "add");
    const proj = await this.project(key);
    await this.log(proj, `Project created (${status})`, "milestone");
    try {
      await this.applyTemplate(`${root}/${key}`, { title, key, date: meta.created.slice(0, 10), name: this.user });
    } catch (e) {
      this.warnings.push(`The project template wasn't copied (${e.message || e}). The desktop app can add it: open the project there and choose Add missing template parts.`);
    }
    return proj;
  }

  // Copy the project template (in the first project folder) into a new project. Text files get
  // their placeholders filled; .link files are copied as they are and become links on the desktop.
  async applyTemplate(dir, values) {
    const tpl = `${this.roots[0]}/${TEMPLATE_DIR}`;
    let entries;
    try { entries = await this.dbx.listAll(tpl); } catch (e) {
      if (e instanceof ApiError && e.status === 409) return 0; // no template
      throw e;
    }
    const base = tpl.toLowerCase() + "/";
    const items = entries.filter((e) => e.path_lower.startsWith(base))
      .map((e) => ({ e, rel: e.path_display.slice(base.length) }))
      .filter(({ rel }) => !rel.split("/").some((part) => part.startsWith(".") || TEMPLATE_SKIP.has(part.toLowerCase()))
        && rel.toLowerCase() !== TEMPLATE_ABOUT)
      .sort((a, b) => a.rel.split("/").length - b.rel.split("/").length || a.rel.localeCompare(b.rel));
    let n = 0;
    const ignoreExisting = async (fn) => {
      try { await fn(); n++; } catch (err) { if (!(err instanceof ApiError && err.status === 409)) throw err; }
    };
    for (const { e, rel } of items) {
      const dest = `${dir}/${rel}`;
      if (e[".tag"] === "folder") await ignoreExisting(() => this.dbx.createFolder(dest));
      else if (TEMPLATE_TEXT.test(e.name)) {
        const text = fillTemplate(await this.dbx.download(e.path_display), values);
        await ignoreExisting(() => this.dbx.upload(dest, text, "add", e.client_modified || null));
      } else await ignoreExisting(() => this.dbx.copy(e.path_display, dest));
    }
    return n;
  }

  async updateProject(proj, changes) {
    const body = {}, rest = { ...changes };
    for (const f of SCHEMA.project_fields) { body[f.name] = f.name in rest ? rest[f.name] : proj[f.name] || ""; delete rest[f.name]; }
    if ("sred" in rest) rest.sred = rest.sred ? "yes" : "no";
    const meta = { ...proj.meta, ...rest, updated: nowIso() };
    if (!meta.created) meta.created = nowIso();
    const ent = this.entries.get(proj.file);
    await this._write(ent.path, renderDoc(meta, SCHEMA.project_fields, body), { rev: ent.rev });
  }

  // Generated SR&ED documents (written by the desktop app) for a year: [{name, path}]
  // Folder (full Dropbox path) holding this project's generated SR&ED documents; same rule as sred.folder().
  sredDir(proj) {
    const own = `${proj.dirLower}/sr&ed`;
    if (this.entries.get(own)?.folder) return this.entries.get(own).path;
    const gen = "/" + GENERATED_SRED.toLowerCase();
    const found = [...this.entries.entries()].filter(([l, e]) => e.folder && l.endsWith(gen)
      && parent(parent(l)) === proj.dirLower && OWN_SRED_DIR.test(basename(parent(e.path))))
      .sort(([a], [b]) => a.localeCompare(b))[0];
    return found ? found[1].path : `${proj.dir}/SR&ED`;
  }

  sredDocs(proj, year) {
    const prefix = `${this.sredDir(proj).toLowerCase()}/${year}/`;
    return [...this.entries.entries()]
      .filter(([l, e]) => l.startsWith(prefix) && !e.folder && l.endsWith(".pdf") && !l.slice(prefix.length).includes("/"))
      .map(([, e]) => ({ name: basename(e.path).replace(/\.pdf$/i, ""), path: e.path }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  // Folders directly inside a project folder setting that aren't projects yet
  // (e.g. projects from before you used Research Tracker).
  candidateFolders() {
    const projectDirs = new Set(this.projectRefs().map((p) => p.dirLower));
    const out = [];
    for (const root of this.roots) {
      const r = root.toLowerCase();
      for (const [lower, ent] of this.entries) {
        if (!ent.folder || parent(lower) !== r) continue;
        const name = basename(ent.path);
        if (name.startsWith(".") || name.startsWith("_") || name.toLowerCase() === INBOX || projectDirs.has(lower)) continue;
        if (this.entries.has(`${lower}/${PROJECT_FILE}`)) continue;
        out.push({ root, name, path: ent.path, lower });
      }
    }
    return out.sort((a, b) => a.name.localeCompare(b.name));
  }

  // Adds only a project.md to the folder; nothing else in it is touched.
  async adoptFolder(folder, status) {
    if (!SCHEMA.project_statuses.includes(status)) status = "active";
    const meta = { title: folder.name, status, tags: "", created: nowIso() };
    await this._write(`${folder.path}/${PROJECT_FILE}`, renderDoc(meta, SCHEMA.project_fields, { summary: "" }), "add");
  }

  // Outlook exports waiting in the project's Correspondence folder (read by the desktop app).
  pendingEmailExports(proj) {
    const prefix = `${proj.dirLower}/correspondence/`;
    return [...this.entries.keys()].filter((l) => l.startsWith(prefix) && /\.(mbox|eml|msg)$/.test(l)
      && !l.slice(prefix.length).includes("/") && !basename(l).startsWith(".")).length;
  }

  conflicts(proj) {
    return [...this.entries.entries()]
      .filter(([l, e]) => l.startsWith(proj.dirLower + "/") && !e.folder && CONFLICT_RE.test(basename(l)) && !basename(l).startsWith("_"))
      .map(([, e]) => e.path.slice(proj.dir.length + 1));
  }

  // ---- items

  _itemFiles(proj, ekey) {
    const prefix = `${proj.dirLower}/${ekey}/`;
    const out = [];
    for (const [lower, ent] of this.entries) {
      if (!lower.startsWith(prefix) || ent.folder) continue;
      const name = lower.slice(prefix.length);
      if (name.includes("/") || !name.endsWith(".md") || name.startsWith(".") || CONFLICT_RE.test(name)) continue;
      out.push(lower);
    }
    return out;
  }

  count(proj, ekey) { return this._itemFiles(proj, ekey).length; }

  async items(proj, ekey, limit = 0) {
    const ent = entityFor(ekey);
    let files = this._itemFiles(proj, ekey);
    if (limit) files = files.sort().reverse().slice(0, limit); // names start with a timestamp
    const items = await pool(files, async (lower) => {
      const text = await this.read(lower);
      if (text === null) return null;
      const { meta, sections } = parseDoc(text, bodyFields(ent));
      if (!meta.id && !meta.created) return null; // not one of ours (e.g. a note in an old project's own "Papers" folder)
      const item = decode(meta, sections, ent);
      item.id = item.id || basename(lower).replace(/\.md$/, "");
      item._file = lower;
      item._meta = meta;
      return item;
    });
    return sortItems(items.filter(Boolean), ent.sort);
  }

  async item(proj, ekey, id) {
    return (await this.items(proj, ekey)).find((i) => i.id === id) || null;
  }

  withDefaults(ent, values) {
    const v = { ...values };
    for (const f of ent.fields) {
      if (f.type === "select" && !f.choices.includes(v[f.name])) v[f.name] = f.choices[0];
      if (f.type === "checkbox" && !(f.name in v)) v[f.name] = false;
    }
    return v;
  }

  async saveItem(proj, ekey, values, existing = null) {
    const ent = entityFor(ekey);
    const bf = bodyFields(ent);
    let meta, path, mode;
    if (existing) {
      const fileEnt = this.entries.get(existing._file);
      meta = { ...existing._meta, updated: nowIso() };
      path = fileEnt.path;
      mode = { rev: fileEnt.rev };
    } else {
      values = this.withDefaults(ent, values);
      const id = newId();
      meta = { id, created: nowIso() };
      const slug = slugify(values[ent.title_field] || "", 30);
      path = `${proj.dir}/${ekey}/${slug ? `${id}-${slug}` : id}.md`;
      mode = "add";
    }
    meta = encodeMeta(meta, values, ent);
    const body = {};
    for (const f of bf) body[f.name] = values[f.name] ?? (existing ? existing[f.name] : "") ?? "";
    await this._write(path, renderDoc(meta, bf, body), mode);
    return meta.id;
  }

  async deleteItem(item) {
    const ent = this.entries.get(item._file);
    if (ent) await this._delete(ent.path);
  }

  // The running timer, shared with the desktop app: "_Running timer.json" in the first project folder.
  _timerPath() { return `${this.roots[0]}/_Running timer.json`; }

  async loadTimer() {
    if (!this.roots.length) return null;
    const lower = this._timerPath().toLowerCase();
    if (!this.entries.has(lower)) return null;
    const text = await this.read(lower);
    try { const t = JSON.parse(text || "null"); return t && t.key && t.started ? t : null; } catch { return null; }
  }

  async saveTimer(state) {
    const { shared: _s, ...clean } = state;
    const lower = this._timerPath().toLowerCase();
    await this._write(this.entries.get(lower)?.path || this._timerPath(), JSON.stringify(clean, null, 1), "overwrite");
  }

  async clearTimer() {
    const ent = this.entries.get(this._timerPath().toLowerCase());
    if (ent) await this._delete(ent.path);
  }

  // Work sessions recorded by the desktop app (activity/sessions.json) and the ones you dismissed.
  async sessions(proj) {
    const lower = `${proj.dirLower}/activity/sessions.json`;
    if (!this.entries.has(lower)) return [];
    try { return JSON.parse((await this.read(lower)) || "{}").sessions || []; } catch { return []; }
  }

  dismissedSessions(proj) {
    const prefix = `${proj.dirLower}/activity/dismissed/`;
    // Use the real file name (the index keys are lower-cased; session ids contain a capital "T").
    return new Set([...this.entries].filter(([l]) => l.startsWith(prefix)).map(([, e]) => basename(e.path).replace(/\.txt$/i, "")));
  }

  async dismissSession(proj, id) {
    await this._write(`${proj.dir}/activity/dismissed/${id}.txt`, `Dismissed ${nowIso().slice(0, 16).replace("T", " ")}\n`, "add");
  }

  // Rewrite "_Time tracking.ics" in the first project folder if your time entries changed.
  async writeTimeFeed() {
    if (!this.roots.length) return false;
    const since = sinceDate();
    const items = [];
    const projects = await this.projects();
    if (!projects.length) return false; // can't see any projects: never replace the calendar with an empty one
    for (const p of projects) {
      for (const t of await this.items(p, "timeline")) {
        if (!t.auto && t.kind === "work" && t.date >= since) items.push([t, p.title]);
      }
    }
    const text = calendar(items);
    const path = `${this.roots[0]}/${FEED}`;
    const lower = path.toLowerCase();
    if (this.entries.has(lower) && (await this.read(lower)) === text) return false;
    await this._write(this.entries.get(lower)?.path || path, text, "overwrite");
    return true;
  }

  // Correct a time entry; what changed is appended to its change history (same format as the desktop app).
  async amendTimeEntry(proj, entry, changes) {
    const show = (v) => (v === null || v === undefined || v === "" ? "(none)" : String(v).replace(/\n/g, " "));
    const diffs = Object.entries(changes).filter(([k, v]) => show(entry[k]) !== show(v)).map(([k, v]) => `${k}: ${show(entry[k])} → ${show(v)}`);
    if (!diffs.length) return false;
    const stamp = nowIso().slice(0, 16).replace("T", " ");
    const line = `${stamp} by ${this.user || "unknown"}: ${diffs.join("; ")}`;
    const history = (entry.history || "").trim();
    await this.saveItem(proj, "timeline", { ...changes, history: history ? `${history}\n${line}` : line }, entry);
    return true;
  }

  async log(proj, text, kind = "change", { auto = true, when = null, hours = null, activity = "", start = "", end = "", source = "manual" } = {}) {
    return this.saveItem(proj, "timeline", {
      date: when || todayIso(), kind, by: this.user, hours, auto, text, activity, start, end, source,
    });
  }

  // Time entries across all projects since a date (for "Time today"): [{entry, project}]
  async recentTime(sinceIso) {
    const out = [];
    for (const p of await this.projects()) {
      for (const t of await this.items(p, "timeline")) {
        if (!t.auto && t.kind === "work" && t.date >= sinceIso) out.push({ entry: t, project: p });
      }
    }
    return out.sort((a, b) => (`${b.entry.date} ${b.entry.start || ""}` > `${a.entry.date} ${a.entry.start || ""}` ? 1 : -1));
  }

  // ---- inbox notes

  noteFiles() {
    const out = [];
    const projects = this.projectRefs();
    const places = [
      ...this.roots.map((r) => ({ dir: `${r}/${INBOX}`.toLowerCase(), project: null })),
      ...projects.map((p) => ({ dir: `${p.dirLower}/${INBOX}`, project: p })),
    ];
    for (const { dir, project } of places) {
      for (const [lower, ent] of this.entries) {
        if (ent.folder || !lower.startsWith(dir + "/")) continue;
        const name = lower.slice(dir.length + 1);
        if (name.includes("/") || name.startsWith(".") || name.startsWith("_") || !NOTE_EXT.test(name)) continue;
        out.push({ lower, ent, project });
      }
    }
    return out;
  }

  async notes() {
    const files = this.noteFiles();
    const notes = await pool(files, async ({ lower, ent, project }) => {
      const text = await this.read(lower);
      if (text === null) return null;
      const name = basename(ent.path);
      const stem = name.replace(NOTE_EXT, "");
      const fallback = /^(untitled|text file|new text document|note)\b/i.test(stem) ? "" : stem;
      const note = parseNote(text, fallback);
      return {
        ...note, title: note.title || (note.body ? "" : "(empty note)"),
        token: lower, path: ent.path, name, project,
        date: (ent.modified || "").slice(0, 10) || todayIso(), modified: ent.modified || "",
      };
    });
    return notes.filter(Boolean).sort((a, b) => (a.modified < b.modified ? 1 : -1));
  }

  async consumeNote(token) {
    const ent = this.entries.get(token);
    if (ent && this.noteFiles().some((n) => n.lower === token)) await this._delete(ent.path);
  }

  async clearCache() {
    await this.kv.clear();
    this.entries = new Map();
    this.outbox = [];
  }
}
