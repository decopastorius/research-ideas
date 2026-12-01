import { SCHEMA } from "./schema.js";
import { APP_VERSION, DROPBOX_APP_KEY, DEFAULT_ROOTS } from "./config.js";
import { AuthError, Dropbox, OfflineError } from "./dropbox.js";
import { ConflictError, ReadOnlyError, Repo, entityFor } from "./repo.js";
import { parseNote, prefill, todayIso } from "./format.js";
import { FEED } from "./timecal.js";
import * as fileActivity from "./activity.js";

const E = SCHEMA.entities;
const LS_SETTINGS = "rt.settings";
const LS_LAST_PROJECT = "rt.lastProject";
const view = document.getElementById("view");
const statusEl = document.getElementById("sync-status");
const CLOSED_OPPORTUNITY = ["submitted", "accepted", "rejected", "skipped"];

// ------------------------------------------------------------------ helpers

const h = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const short = (s, n = 90) => { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length <= n ? s : s.slice(0, n - 1) + "…"; };
const enc = encodeURIComponent;
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : "");

function lsGet(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } }
function lsSet(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* blocked */ } }

function loadSettings() {
  const s = lsGet(LS_SETTINGS, {});
  // "/Research Projects" was the built-in default before; treat it as "not chosen" so the current default applies.
  const chosen = s.roots && s.roots.length && !(s.roots.length === 1 && s.roots[0] === "/Research Projects");
  // A key built into config.js always wins, so replacing it there takes effect on every phone.
  return { appKey: DROPBOX_APP_KEY || s.appKey || "", roots: chosen ? s.roots : DEFAULT_ROOTS, name: s.name || "" };
}

let settings = loadSettings();
let dbx = null;
let repo = null;
const state = { pendingNote: null };
// Every screen render takes a number; a render overtaken by a newer one (e.g. after a background
// sync) stops before touching the page, so two renders never interleave.
let routeSeq = 0;

function toast(msg, { link = null, linkText = "", error = false, ms = 4000 } = {}) {
  const el = document.getElementById("toast");
  el.innerHTML = h(msg) + (link ? ` <a href="${h(link)}">${h(linkText)}</a>` : "");
  el.className = "toast show" + (error ? " error" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.className = "toast"; }, ms);
}

function showError(e) {
  // Expected situations (signed out, conflicts, view-only folders) are shown to the user, not logged as errors.
  if (!(e instanceof AuthError || e instanceof ConflictError || e instanceof ReadOnlyError || e instanceof OfflineError)) console.error(e);
  if (e instanceof ConflictError || e instanceof ReadOnlyError) toast(e.message, { error: true, ms: 7000 });
  else if (e instanceof OfflineError) toast("You're offline. Changes are saved on the phone and will sync later.");
  else if (e instanceof AuthError) {
    if (dbx && !dbx.signedIn) { repo = null; renderStatus(); }
    toast("Please sign in to Dropbox again.", { error: true });
    route();
  }
  else toast(`Something went wrong: ${e.message}`, { error: true, ms: 7000 });
}

function renderStatus() {
  if (!repo) { statusEl.textContent = ""; return; }
  let text, cls = "";
  if (repo.syncing) text = "Syncing…";
  else if (repo.offline) { text = repo.pending ? `Offline · ${repo.pending} change${repo.pending > 1 ? "s" : ""} waiting` : "Offline"; cls = "warn"; }
  else if (repo.pending) text = `${repo.pending} waiting to sync`;
  else text = repo.lastSync ? "Synced" : "";
  statusEl.textContent = text;
  statusEl.className = "sync " + cls;
  if (repo.warnings.length) {
    const w = repo.warnings.splice(0);
    toast(w.join(" "), { error: true, ms: 9000 });
  }
}

function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "").split("#")[0];
  const [path, query] = raw.split("?");
  return { parts: path.split("/").filter(Boolean).map(decodeURIComponent), q: new URLSearchParams(query || "") };
}

function setActiveTab(name) {
  document.querySelectorAll(".tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === name));
}

// ------------------------------------------------------------------ time tracking

const ACTIVITIES = [...SCHEMA.sred.activities, SCHEMA.sred.non_sred];
const NON_SRED = SCHEMA.sred.non_sred;
const LS_TIMER = "rt.timer"; // local cache of the shared running timer (_Running timer.json in Dropbox)
const getTimer = () => lsGet(LS_TIMER, null);
async function setTimer(state) {
  lsSet(LS_TIMER, state);
  renderTimer();
  if (repo) await repo.saveTimer(state).catch(showError);
}
async function clearTimer() {
  try { localStorage.removeItem(LS_TIMER); } catch { /* blocked */ }
  renderTimer();
  if (repo) await repo.clearTimer().catch(showError);
}
// Pick up a timer started, changed or stopped on another device.
async function refreshTimer() {
  if (!repo) return;
  const shared = await repo.loadTimer().catch(() => undefined);
  if (shared === undefined) return; // couldn't read: keep what we have
  const local = getTimer();
  if (!shared && local && !local.shared) {
    // Started before timers were shared, or offline: share it now.
    await repo.saveTimer(local).catch(() => {});
    lsSet(LS_TIMER, { ...local, shared: true });
    return;
  }
  const strip = (t) => { if (!t) return null; const { shared: _s, ...rest } = t; return rest; };
  if (JSON.stringify(strip(shared)) !== JSON.stringify(strip(local))) {
    if (shared) lsSet(LS_TIMER, { ...shared, shared: true });
    else { try { localStorage.removeItem(LS_TIMER); } catch { /* blocked */ } }
    renderTimer();
  }
}
const LS_ACTIVITY = "rt.lastActivity";
const hhmm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;

function minutesBetween(start, end) {
  const m = (t) => { const x = /^(\d{1,2}):(\d{2})$/.exec(t || ""); return x ? Number(x[1]) * 60 + Number(x[2]) : null; };
  const a = m(start), b = m(end);
  return a !== null && b !== null && b > a ? b - a : null;
}

const activityLabel = (a) => (a === NON_SRED ? "Not SR&ED" : a);
const activitySelect = (name = "activity", selected = lsGet(LS_ACTIVITY, "")) =>
  `<select name="${name}" aria-label="SR&amp;ED activity"><option value="">SR&amp;ED activity…</option>${
    ACTIVITIES.map((a) => `<option value="${h(a)}" ${a === selected ? "selected" : ""}>${h(activityLabel(a))}</option>`).join("")}</select>`;

// A bottom sheet asking what you're working on and which activity it is.
// Resolves to {note, activity} (activity "" = decide later) or null if closed.
function timerSheet({ note = "", activity = "", title = "What are you working on?", confirm = "Done", allowLater = true } = {}) {
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.className = "sheet-wrap";
    wrap.innerHTML = `<div class="sheet" role="dialog" aria-modal="true" aria-label="${h(title)}">
      <h2>${h(title)}</h2>
      <input id="sheet-note" placeholder="e.g. Revise cohort definition" value="${h(note)}" autocomplete="off">
      <p class="muted small">SR&amp;ED activity</p>
      <div class="activity-grid">${ACTIVITIES.map((a) => `<button type="button" class="chip ${a === activity ? "on" : ""} ${
        a === NON_SRED ? "non-sred" : ""}" data-a="${h(a)}">${h(a === NON_SRED ? "Not SR&ED" : a)}</button>`).join("")}</div>
      <div class="row-inline sheet-actions">
        ${allowLater ? `<button type="button" class="btn" id="sheet-later">Decide later</button>` : ""}
        <button type="button" class="btn primary" id="sheet-ok">${h(confirm)}</button>
      </div></div>`;
    document.body.appendChild(wrap);
    let chosen = activity;
    const close = (value) => { wrap.remove(); resolve(value); };
    wrap.querySelectorAll(".activity-grid .chip").forEach((b) => (b.onclick = () => {
      chosen = b.dataset.a;
      wrap.querySelectorAll(".activity-grid .chip").forEach((x) => x.classList.toggle("on", x === b));
    }));
    const note_ = () => wrap.querySelector("#sheet-note").value.trim();
    wrap.querySelector("#sheet-ok").onclick = () => {
      if (!allowLater && !chosen) return toast("Choose an activity (or Not SR&ED).", { error: true });
      close({ note: note_(), activity: chosen });
    };
    const later = wrap.querySelector("#sheet-later");
    if (later) later.onclick = () => close({ note: note_(), activity: chosen || "" });
    wrap.addEventListener("click", (ev) => { if (ev.target === wrap) close(null); });
  });
}

function renderTimer() {
  const bar = document.getElementById("timer");
  const t = getTimer();
  if (!t || !repo) { bar.hidden = true; return; }
  const mins = Math.max(0, Math.round((Date.now() - new Date(t.started).getTime()) / 60000));
  bar.hidden = false;
  bar.innerHTML = `<button class="timer-info" id="timer-edit" aria-label="Edit running timer">⏱ <strong>${Math.floor(mins / 60)}h ${
    String(mins % 60).padStart(2, "0")}m</strong> · ${h(short(t.title, 22))}${t.note ? ` · ${h(short(t.note, 26))}` : ""}<br>
    ${t.activity ? `<span class="badge">${h(t.activity === NON_SRED ? "Not SR&ED" : t.activity)}</span>`
      : `<span class="badge q">Choose activity</span>`}</button>
    <button class="btn small primary" id="timer-stop">Stop</button>`;
  document.getElementById("timer-stop").onclick = stopTimer;
  document.getElementById("timer-edit").onclick = editTimer;
}
setInterval(renderTimer, 30000);

async function editTimer() {
  const t = getTimer();
  if (!t) return;
  const r = await timerSheet({ note: t.note, activity: t.activity, title: "Running timer" });
  if (!r) return;
  const now = getTimer();
  if (!now) return;
  await setTimer({ ...now, note: r.note, activity: r.activity, shared: true });
  if (r.activity) lsSet(LS_ACTIVITY, r.activity);
  renderTimer();
}

// Start the clock at once, then ask what it's for (you can answer later).
async function startTimer(proj, activity = "", note = "") {
  await refreshTimer();
  if (getTimer()) return toast("A timer is already running. Stop it first.", { error: true });
  await setTimer({ key: proj.key, title: proj.title, activity, note, started: new Date().toISOString(), shared: true });
  lsSet(LS_LAST_PROJECT, proj.key);
  renderTimer();
  if (!activity) await editTimer();
  else lsSet(LS_ACTIVITY, activity);
}

async function stopTimer() {
  await refreshTimer();
  let t = getTimer();
  if (!t) return toast("The timer was already stopped (on another device).");
  const ended = new Date();
  if (!t.activity) {
    const r = await timerSheet({ note: t.note, activity: "", title: "Which activity was this?", confirm: "Stop & save" });
    if (!r) return; // closed: keep timing
    t = { ...t, note: r.note, activity: r.activity };
  }
  const started = new Date(t.started);
  const minutes = Math.max(1, Math.round((ended - started) / 60000));
  const proj = await repo.project(t.key);
  if (!proj) { await clearTimer(); return toast("That project no longer exists.", { error: true }); }
  const sameDay = todayIso(started) === todayIso(ended);
  try {
    const id = await repo.log(proj, t.note || `${t.activity || "Work"} (timer)`, "work", {
      auto: false, when: todayIso(started), hours: Math.round(minutes / 60 * 100) / 100, activity: t.activity || "",
      start: hhmm(started), end: sameDay ? hhmm(ended) : "", source: "timer",
    });
    if (t.activity) lsSet(LS_ACTIVITY, t.activity);
    await clearTimer();
    toast(`Logged ${Math.floor(minutes / 60)}h ${minutes % 60}m in ${short(proj.title, 30)}.`,
      { link: `#/p/${enc(proj.key)}/timeline/${enc(id)}`, linkText: "Edit", ms: 7000 });
    refreshTimeFeed();
    rerenderIfIdle();
  } catch (e) { showError(e); }
}

// Keep "_Time tracking.ics" (your time as an Outlook calendar) current; never blocks the UI.
let feedChain = Promise.resolve();
function refreshTimeFeed() {
  if (!repo) return;
  feedChain = feedChain.then(() => repo.writeTimeFeed()).catch(() => {});
}

// ------------------------------------------------------------------ startup & sign-in

const standalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

async function start() {
  // Ask the browser not to clear this app's storage (keeps you signed in and the offline copy).
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
  if (!window.isSecureContext || !crypto.subtle) {
    view.innerHTML = `<section class="card warn"><h1>Needs a secure address</h1>
      <p>Open this page over <strong>https://</strong> (or on localhost). Browsers only allow secure sign-in there.</p></section>`;
    return;
  }
  if ("serviceWorker" in navigator && location.protocol === "https:") navigator.serviceWorker.register("sw.js").catch(() => {});
  const params = new URLSearchParams(location.search);
  if (params.get("code") || params.get("error")) {
    const appKey = settings.appKey;
    history.replaceState(null, "", location.pathname + location.hash);
    if (params.get("error")) toast(params.get("error_description") || "Dropbox sign-in was cancelled.", { error: true });
    else {
      try { await new Dropbox(appKey, redirectUri()).finishSignIn(params.get("code"), params.get("state") || ""); }
      catch (e) { lsSet("rt.signinError", { message: `${e.message} If you're using the home-screen app, try “sign in with a code”.`,
        code: e.code || "", kind: "redirect", when: new Date().toLocaleString(), standalone: standalone() }); }
    }
  }
  await connect();
  window.addEventListener("hashchange", route);
  window.addEventListener("online", () => repo && repo.sync().then(route).catch(showError));
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && repo) repo.sync().then(rerenderIfIdle).catch(showError);
  });
  route();
}

// Always the folder address (".../research-ideas/"), which is what's registered with Dropbox,
// even if the page was opened as ".../index.html".
const redirectUri = () => location.origin + location.pathname.replace(/index\.html$/, "");

async function connect() {
  dbx = settings.appKey ? new Dropbox(settings.appKey, redirectUri()) : null;
  repo = null;
  if (!dbx || !dbx.signedIn) { renderStatus(); return; }
  try { localStorage.removeItem("rt.signinError"); } catch { /* blocked */ }
  repo = new Repo(dbx, settings, renderStatus);
  await repo.init();
  if (!settings.name) {
    try {
      const acct = await dbx.account();
      settings.name = acct.name.display_name;
      lsSet(LS_SETTINGS, settings);
      repo.user = settings.name;
    } catch { /* offline; ask later */ }
  }
  if (!repo.lastSync) {
    // First time on this device: show progress while reading the project folders.
    view.innerHTML = `<section class="card loading-card"><h2>Reading your Dropbox…</h2>
      <p class="muted" id="sync-progress">Looking in ${settings.roots.map((r) => `<code>${h(r)}</code>`).join(" and ")}</p>
      <p class="muted small">Only the app's own files are read; this happens once, later visits open instantly.</p></section>`;
    repo.onProgress = (done, total) => {
      const el = document.getElementById("sync-progress");
      if (el && total) el.textContent = `Checked ${done} of ${total} folders`;
    };
  }
  const first = repo.sync().catch(showError);
  if (!repo.lastSync) { await first; repo.onProgress = () => {}; } // nothing cached yet: wait for the first listing
  else first.then(rerenderIfIdle);
}

let lastInteraction = 0;
document.addEventListener("input", () => { lastInteraction = Date.now(); });
function rerenderIfIdle() {
  // Refresh with new data, but never wipe out something the user is typing.
  const active = document.activeElement;
  const typing = active && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName);
  if (!typing && Date.now() - lastInteraction > 3000 && !/\/(new|edit)\b|\/new-project/.test(location.hash)) route();
}

function welcomeView() {
  routeSeq++;
  setActiveTab("");
  const needsKey = !settings.appKey;
  view.innerHTML = `
  <section class="card welcome">
    <h1>Research Tracker</h1>
    <p>Your research projects, from your Dropbox. Everything stays in your Dropbox; this page only talks to Dropbox directly.</p>
    ${needsKey ? `
      <label>Dropbox app key <span class="muted">from the app you registered at dropbox.com/developers (see the README)</span>
        <input id="appkey" autocomplete="off" autocapitalize="off" spellcheck="false"></label>` : ""}
    ${standalone() ? `
    <div class="code-flow">
      <p><strong>Sign in once with a code.</strong> You'll stay signed in on this home-screen app afterwards.</p>
      <ol class="small">
        <li>Tap <strong>Get a code</strong>. Dropbox opens, either on top of this app or in your browser (e.g. Chrome).</li>
        <li>Tap <strong>Allow</strong>, then press and hold the code and tap <strong>Copy</strong>.</li>
        <li>Come back to <strong>this</strong> app: tap <strong>Done</strong> (top left), or if Dropbox opened in your browser,
          swipe up and switch back to the <strong>Research</strong> app. Don't paste it into a browser tab.</li>
        <li>Paste the code below and tap <strong>Sign in</strong>.</li>
      </ol>
      <a class="btn primary big" id="getcode" target="_blank" rel="noopener" aria-disabled="true">Get a code</a>
      <input id="code" placeholder="Paste the code" autocomplete="off" autocapitalize="off" spellcheck="false">
      <button class="btn primary big" id="usecode">Sign in</button>
      <details><summary class="small">Other way: connect directly</summary><a class="btn" id="signin" aria-disabled="true">Connect Dropbox</a></details>
    </div>` : `
    <a class="btn primary big" id="signin" aria-disabled="true">Connect Dropbox</a>
    <details class="code-flow">
      <summary>Sign-in not sticking? Sign in with a code instead</summary>
      <p class="muted">Tap “Get a code”, approve in Dropbox, copy the code it shows, then paste it here.</p>
      <a class="btn" id="getcode" target="_blank" rel="noopener" aria-disabled="true">Get a code</a>
      <input id="code" placeholder="Paste the code" autocomplete="off" autocapitalize="off" spellcheck="false">
      <button class="btn primary" id="usecode">Sign in</button>
    </details>`}
  </section>`;
  const keyInput = document.getElementById("appkey");
  const ensureKey = () => {
    if (keyInput) {
      const k = keyInput.value.trim();
      if (!k) { toast("Enter your Dropbox app key first.", { error: true }); return null; }
      settings.appKey = k;
      lsSet(LS_SETTINGS, settings);
    }
    return new Dropbox(settings.appKey, redirectUri());
  };
  // Fill in the sign-in links as soon as the key is known, so a tap opens them straight away.
  const links = [document.getElementById("signin"), document.getElementById("getcode")];
  const prepare = async () => {
    if (!settings.appKey) return;
    const { redirectUrl, codeUrl } = await new Dropbox(settings.appKey, redirectUri()).prepareSignIn();
    links[0].href = redirectUrl;
    links[1].href = codeUrl;
    links.forEach((a) => a.removeAttribute("aria-disabled"));
  };
  links.forEach((a) => a.addEventListener("click", (ev) => {
    if (!a.getAttribute("href")) { ev.preventDefault(); ensureKey() && prepare(); toast("Getting the sign-in ready. Tap again.", {}); }
  }));
  if (keyInput) keyInput.addEventListener("change", () => { if (ensureKey()) prepare(); });
  prepare().catch(showError);
  document.getElementById("usecode").onclick = async () => {
    const d = ensureKey(); if (!d) return;
    const code = document.getElementById("code").value.trim();
    if (!code) return;
    const btn = document.getElementById("usecode");
    btn.disabled = true;
    try { await d.finishSignIn(code); await connect(); go("#/"); }
    catch (e) { showSignInError(e, code); }
    finally { btn.disabled = false; }
  };
  const last = lsGet("rt.signinError", null);
  if (last) showSignInError(last);
}

// Keep sign-in problems on screen (with details) instead of a message that disappears.
function showSignInError(e, code = "") {
  const info = e.when ? e : {
    message: e.message || String(e), code: e.code || "", kind: e.constructor ? e.constructor.name : "",
    when: new Date().toLocaleString(), standalone: standalone(),
    pasted: code ? `${code.length} characters, starts “${code.slice(0, 3)}”` : "",
  };
  lsSet("rt.signinError", info);
  let box = document.getElementById("signin-error");
  if (!box) {
    box = document.createElement("section");
    box.id = "signin-error";
    box.className = "card warn";
    view.appendChild(box);
  }
  box.innerHTML = `<strong>Sign-in didn't work</strong><p>${h(info.message)}</p>
    <p class="muted small">Details: ${h([info.kind, info.code, info.pasted, info.standalone ? "home-screen app" : "browser tab", info.when]
      .filter(Boolean).join(" · "))}</p>`;
  box.scrollIntoView({ block: "nearest" });
}

// ------------------------------------------------------------------ router

async function route() {
  const { parts, q } = parseHash();
  renderTimer();
  refreshTimer();
  if (parts[0] === "setup") return setupLink(q);
  if (!repo) return welcomeView();
  try {
    if (!parts.length) return await homeView();
    if (parts[0] === "inbox") return await inboxView();
    if (parts[0] === "search") return await searchView(q.get("q") || "");
    if (parts[0] === "settings") return settingsView();
    if (parts[0] === "new-project") return newProjectView();
    if (parts[0] === "adopt") return adoptView();
    if (parts[0] === "folders") return await foldersView(q.get("path") || "");
    if (parts[0] === "p" && parts.length === 2) return await projectView(parts[1]);
    if (parts[0] === "p" && parts[2] === "timeline" && parts[3]) return await timeEntryView(parts[1], parts[3]);
    if (parts[0] === "p" && parts[2] === "timeline") return await timelineView(parts[1]);
    if (parts[0] === "p" && parts[2] === "edit") return await projectEditView(parts[1]);
    if (parts[0] === "p" && parts.length === 4) return await itemView(parts[1], parts[2], parts[3]);
    go("#/");
  } catch (e) {
    if (!repo) return welcomeView(); // signed out while this screen was loading
    showError(e);
  }
}

function setupLink(q) {
  if (q.get("key")) settings.appKey = q.get("key");
  if (q.get("roots")) settings.roots = q.get("roots").split("|").filter(Boolean);
  lsSet(LS_SETTINGS, settings);
  toast("Settings applied from your setup link.");
  connect().then(() => go("#/"));
}

// ------------------------------------------------------------------ home

const CAPTURE = [
  { id: "actions", label: "To do" },
  { id: "question", label: "Question", dest: "actions", extra: { kind: "question" } },
  { id: "log", label: "Work log" },
  { id: "discussions", label: "Discussion" },
  { id: "papers", label: "Paper" },
  { id: "hypotheses", label: "Hypothesis" },
  { id: "analyses", label: "Analysis" },
  { id: "project", label: "New idea" },
];

async function dashboardData(projects) {
  const today = todayIso();
  const horizon = new Date(Date.now() + 90 * 864e5).toISOString().slice(0, 10);
  const past = new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10);
  const deadlines = [], actions = [];
  await Promise.all(projects.map(async (p) => {
    const [acts, hyps, opps, data] = await Promise.all(
      ["actions", "hypotheses", "opportunities", "datasets"].map((k) => repo.items(p, k)));
    p.openActions = acts.filter((a) => !a.done).length;
    p.openHyps = hyps.filter((x) => x.status === "open").length;
    for (const a of acts) if (!a.done) actions.push({ ...a, project: p });
    for (const o of opps) {
      if (o.deadline && o.deadline >= today && o.deadline <= horizon && !CLOSED_OPPORTUNITY.includes(o.status)) {
        deadlines.push({ date: o.deadline, label: o.name, badge: o.kind, project: p, anchor: "opportunities" });
      }
    }
    for (const d of data) {
      for (const [f, what] of [["access_expires", "data access expires"], ["ethics_expires", "ethics approval expires"]]) {
        if (d[f] && d[f] >= past && d[f] <= horizon && !["expired", "declined"].includes(d.access_status)) {
          deadlines.push({ date: d[f], label: `${d.name}: ${what}`, badge: "dataset", project: p, anchor: "datasets" });
        }
      }
    }
  }));
  deadlines.sort((a, b) => (a.date < b.date ? -1 : 1));
  actions.sort((a, b) => ((!a.due_date) - (!b.due_date)) || (a.due_date < b.due_date ? -1 : a.due_date > b.due_date ? 1 : 0));
  return { deadlines, actions, today };
}

async function homeView() {
  setActiveTab("home");
  const seq = ++routeSeq;
  const projects = (await repo.projects()).sort((a, b) => (a.updated < b.updated ? 1 : -1));
  const noteCount = repo.noteFiles().length;
  const candidates = repo.candidateFolders().length;
  const writable = projects;
  const last = lsGet(LS_LAST_PROJECT, "");
  const { deadlines, actions, today } = await dashboardData(projects);
  const recent = await repo.recentTime(todayIso());
  const pendingWork = [];
  for (const p of projects) {
    const sessions = await repo.sessions(p);
    if (!sessions.length) continue;
    const entries = await repo.items(p, "timeline");
    for (const s of fileActivity.unlogged(sessions, entries, repo.dismissedSessions(p))) pendingWork.push({ project: p, session: s });
  }
  pendingWork.sort((a, b) => (a.session.start < b.session.start ? 1 : -1));
  if (seq !== routeSeq) return;
  const missing = repo.missingRoots.length
    ? `<div class="card warn">Folder not found in your Dropbox: ${repo.missingRoots.map((r) => `<code>${h(r)}</code>`).join(", ")}.
      <span class="muted small">(Dropbox says: ${h(repo.missingReason || "not found")})</span>
      <a class="btn primary" href="#/folders">Choose your project folders</a></div>` : "";

  const running = getTimer();
  view.innerHTML = `
  ${missing}
  <section class="card track">
    <div class="row-inline">
      <select id="track-project" aria-label="Project to track time for">
        ${writable.map((p) => `<option value="${h(p.key)}" ${p.key === last ? "selected" : ""}>${h(short(p.title, 40))}</option>`).join("")}
      </select>
      <button class="btn primary big" id="track-start" ${running || !writable.length ? "disabled" : ""}>${running ? "Timing…" : "▶ Start"}</button>
    </div>
  </section>

  ${recent.length ? `<section class="card" id="time-today"><h2>Time today</h2>
    ${recent.map(({ entry: t, project: p }) => `<a class="line" href="#/p/${enc(p.key)}/timeline/${enc(t.id)}">
      <span class="date">${t.start ? h(t.start) + (t.end ? `–${h(t.end)}` : "") : "—"}</span>
      <span>${h(t.text)}<br><span class="muted small">${h(short(p.title, 30))} · ${t.hours ? `${t.hours} h · ` : ""}${
        t.activity ? h(activityLabel(t.activity)) : '<span class="overdue">choose activity</span>'}</span></span></a>`).join("")}
  </section>` : ""}

  ${pendingWork.length ? `<section class="card" id="unlogged"><h2>Work without a time entry</h2>
    <p class="muted small">Files you saved or code you committed while no time entry was running.</p>
    ${pendingWork.map(({ project: p, session: s }, i) => {
      const [st, en] = fileActivity.suggestedTimes(s);
      return `<div class="line session-row"><span class="date">${h(s.date.slice(5))}<br>${h(st)}</span>
        <span><strong>${h(short(p.title, 30))}</strong> ${h(st)}–${h(en)}<br>
          <span class="muted small">${h(short(fileActivity.describe(s), 90))}</span>
          <span class="row-inline session-actions"><button class="btn small primary" data-log="${i}">Log</button>
          <button class="btn small" data-dismiss="${i}">Dismiss</button></span></span></div>`;
    }).join("")}
  </section>` : ""}

  <section class="card capture">
    <textarea id="cap-text" rows="3" placeholder="Jot something down… (first line is the title)"></textarea>
    <div class="chips" role="radiogroup" aria-label="What is it?">
      ${CAPTURE.map((c, i) => `<button type="button" class="chip${i === 0 ? " on" : ""}" data-id="${c.id}" role="radio" aria-checked="${i === 0}">${h(c.label)}</button>`).join("")}
    </div>
    <div class="row-inline">
      <select id="cap-project" aria-label="Project">
        ${writable.length ? "" : `<option value="">No projects yet</option>`}
        ${writable.map((p) => `<option value="${h(p.key)}" ${p.key === last ? "selected" : ""}>${h(short(p.title, 40))}</option>`).join("")}
      </select>
      <button class="btn primary" id="cap-save">Save</button>
    </div>
    <div class="row-inline cap-log" id="cap-log" hidden>
      ${activitySelect("cap-activity")}
      <input type="number" id="cap-hours" step="0.25" min="0" placeholder="hrs" inputmode="decimal" aria-label="Hours">
    </div>
  </section>

  ${noteCount ? `<a class="card banner" href="#/inbox"><strong>${noteCount} note${noteCount > 1 ? "s" : ""}</strong> in your inbox to file →</a>` : ""}

  ${deadlines.length ? `<section class="card"><h2>Deadlines</h2>
    ${deadlines.map((d) => `<a class="line" href="#/p/${enc(d.project.key)}#${d.anchor}">
      <span class="date ${d.date < today ? "overdue" : ""}">${h(d.date.slice(5))}</span>
      <span><strong>${h(d.label)}</strong> <span class="badge">${h(d.badge)}</span><br><span class="muted">${h(d.project.title)}</span></span></a>`).join("")}
  </section>` : ""}

  <section class="card"><h2>Next actions</h2>
    ${actions.length ? actions.slice(0, 20).map((a) => actionRow(a, a.project, today, true)).join("") : `<p class="muted">Nothing on your list.</p>`}
  </section>

  <section class="card"><h2>Projects</h2>
    ${projects.length ? SCHEMA.project_statuses.filter((s) => projects.some((p) => p.status === s)).map((s) => `
      <h3><span class="stage stage-${s}">${s}</span></h3>
      ${projects.filter((p) => p.status === s).map((p) => `
        <a class="line" href="#/p/${enc(p.key)}"><span><strong>${h(p.title)}</strong>
          <br><span class="muted">${[p.openHyps ? `${p.openHyps} open hyp.` : "", p.openActions ? `${p.openActions} to do` : ""].filter(Boolean).join(" · ") || h(short(p.summary, 70))}</span></span></a>`).join("")}`).join("")
      : `<p class="muted">No projects found in ${settings.roots.map((r) => `<code>${h(r)}</code>`).join(", ")}.</p>`}
    <a class="btn" href="#/new-project">+ New research idea</a>
    ${candidates ? `<a class="btn" href="#/adopt">Add existing folders (${candidates})</a>` : ""}
  </section>`;

  bindActionToggles();
  let chosen = CAPTURE[0];
  const chips = [...view.querySelectorAll(".chip")];
  const projSel = document.getElementById("cap-project");
  const pick = (id) => {
    chosen = CAPTURE.find((c) => c.id === id) || CAPTURE[0];
    chips.forEach((c) => { const on = c.dataset.id === chosen.id; c.classList.toggle("on", on); c.setAttribute("aria-checked", on); });
    projSel.disabled = chosen.id === "project";
    document.getElementById("cap-log").hidden = chosen.id !== "log";
  };
  view.querySelectorAll("[data-log]").forEach((b) => (b.onclick = async () => {
    const { project: p, session: s } = pendingWork[Number(b.dataset.log)];
    const [st, en] = fileActivity.suggestedTimes(s);
    const r = await timerSheet({ note: fileActivity.describe(s), title: `Log ${s.date} ${st}–${en}`, confirm: "Log it" });
    if (!r) return;
    try {
      const minutes = minutesBetween(st, en) || 15;
      await repo.log(p, r.note || fileActivity.describe(s), "work", { auto: false, when: s.date, start: st, end: en,
        hours: Math.round(minutes / 60 * 100) / 100, activity: r.activity, source: "activity" });
      toast("Logged. You can adjust the times in Time today.");
      refreshTimeFeed();
      homeView();
    } catch (e) { showError(e); }
  }));
  view.querySelectorAll("[data-dismiss]").forEach((b) => (b.onclick = async () => {
    const { project: p, session: s } = pendingWork[Number(b.dataset.dismiss)];
    try { await repo.dismissSession(p, s.id); homeView(); } catch (e) { showError(e); }
  }));
  document.getElementById("track-start").onclick = async () => {
    const proj = await repo.project(document.getElementById("track-project").value);
    if (!proj) return toast("Create a project first.", { error: true });
    await startTimer(proj);
    homeView();
  };
  chips.forEach((c) => (c.onclick = () => pick(c.dataset.id)));
  const text = document.getElementById("cap-text");
  text.addEventListener("input", () => {
    // Typing "todo:", "paper:", "met:"… picks the type automatically.
    const n = parseNote(text.value);
    if (!n.dest) return;
    const id = n.dest === "actions" && n.extra.kind === "question" ? "question" : n.dest;
    if (CAPTURE.some((c) => c.id === id)) pick(id);
  });
  document.getElementById("cap-save").onclick = async (ev) => {
    const btn = ev.currentTarget;
    const note = parseNote(text.value);
    if (!note.title && !note.body) { text.focus(); return; }
    btn.disabled = true;
    try {
      if (chosen.id === "project") {
        const p = await repo.createProject({ title: note.title || short(note.body, 60), summary: note.body });
        text.value = "";
        toast(`New idea saved.`, { link: `#/p/${enc(p.key)}`, linkText: "Open" });
        return homeView();
      }
      const proj = await repo.project(projSel.value);
      if (!proj) { toast("Create a project first.", { error: true }); return; }
      lsSet(LS_LAST_PROJECT, proj.key);
      if (chosen.id === "log") {
        const activity = view.querySelector('select[name="cap-activity"]').value;
        const hours = parseFloat(document.getElementById("cap-hours").value);
        if (activity) lsSet(LS_ACTIVITY, activity);
        await repo.log(proj, note.title + (note.body ? `: ${note.body}` : ""), "work",
          { auto: false, activity, hours: isNaN(hours) || hours <= 0 ? null : hours });
        document.getElementById("cap-hours").value = "";
        text.value = "";
        toast(`Logged in ${proj.title}.`);
        refreshTimeFeed();
        return;
      }
      const dest = chosen.dest || chosen.id;
      const ent = E[dest];
      const values = { ...prefill(note, dest), ...(chosen.extra || {}) };
      if (dest === "papers" && !values.title) values.title = note.doi || note.title;
      if (!values[ent.title_field]) { toast(`Add a title for the ${ent.singular.toLowerCase()}.`, { error: true }); return; }
      const id = await repo.saveItem(proj, dest, values);
      await logAdded(proj, dest, values);
      text.value = "";
      toast(`Saved to ${short(proj.title, 30)}.`, { link: `#/p/${enc(proj.key)}/${dest}/${enc(id)}`, linkText: "Add details" });
      if (dest === "actions") homeView();
    } catch (e) { showError(e); } finally { btn.disabled = false; }
  };
}

function actionRow(a, proj, today, showProject = false) {
  return `<div class="line action ${a.done ? "done" : ""}">
    <button class="check" data-project="${h(proj.key)}" data-id="${h(a.id)}" aria-label="${a.done ? "Mark not done" : "Mark done"}">${a.done ? "✓" : ""}</button>
    <a href="#/p/${enc(proj.key)}/actions/${enc(a.id)}"><span>${a.kind === "question" ? `<span class="badge q">?</span> ` : ""}${h(a.text)}</span>
      <span class="muted small">${a.due_date ? `<span class="${a.due_date < today && !a.done ? "overdue" : ""}">due ${h(a.due_date)}</span>` : ""}${showProject ? `${a.due_date ? " · " : ""}${h(short(proj.title, 40))}` : ""}</span></a>
  </div>`;
}

function bindActionToggles() {
  view.querySelectorAll("button.check").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const proj = await repo.project(b.dataset.project);
      const item = await repo.item(proj, "actions", b.dataset.id);
      const done = !item.done;
      await repo.saveItem(proj, "actions", { done }, item);
      const verb = done ? (item.kind === "question" ? "answered" : "done") : "reopened";
      await repo.log(proj, `${item.kind[0].toUpperCase()}${item.kind.slice(1)} ${verb}: ${short(item.text, 80)}`);
      b.closest(".action").classList.toggle("done", done);
      b.textContent = done ? "✓" : "";
    } catch (e) { showError(e); } finally { b.disabled = false; }
  }));
}

async function logAdded(proj, ekey, values) {
  const ent = E[ekey];
  const kind = { discussions: "discussion", analyses: "analysis" }[ekey] || "change";
  await repo.log(proj, `Added ${ent.singular.toLowerCase()}: ${short(values[ent.title_field], 80)}`, kind, { when: values.date || null });
}

// ------------------------------------------------------------------ project

async function projectView(key) {
  setActiveTab("home");
  const seq = ++routeSeq;
  const proj = await repo.project(key);
  if (seq !== routeSeq) return;
  if (!proj) { toast("Project not found."); return go("#/"); }
  const today = todayIso();
  const sections = {};
  await Promise.all(SCHEMA.section_order.map(async (k) => { sections[k] = await repo.items(proj, k); }));
  const refs = await refLookup(proj);
  const timeline = await repo.items(proj, "timeline", 15);
  const conflicts = repo.conflicts(proj);
  const sredHtml = proj.sred ? sredPanel(proj, sections, timeline.length ? await repo.items(proj, "timeline") : []) : "";
  if (seq !== routeSeq) return;
  const open = new Set(lsGet("rt.open", ["actions", "hypotheses"]));

  view.innerHTML = `
  <a class="back" href="#/">‹ All projects</a>
  <h1>${h(proj.title)}</h1>
  <div class="tags">
    <select id="stage" class="stage stage-${proj.status}" aria-label="Stage">
      ${SCHEMA.project_statuses.map((s) => `<option ${s === proj.status ? "selected" : ""}>${s}</option>`).join("")}
    </select>
    ${proj.tags.split(",").filter((t) => t.trim()).map((t) => `<span class="tag">${h(t.trim())}</span>`).join("")}
    <a class="small" href="#/p/${enc(proj.key)}/edit">Edit</a>
    <a class="small" href="${dropboxUrl(proj.dir)}" target="_blank" rel="noopener">Open folder in Dropbox ↗</a>
  </div>
  ${conflicts.length ? `<div class="card warn"><strong>Conflicting edits.</strong> Dropbox kept two versions of: ${conflicts.map((c) => `<code>${h(c)}</code>`).join(", ")}. Merge them on your computer.</div>` : ""}
  ${repo.pendingEmailExports(proj) ? `<div class="card banner">${repo.pendingEmailExports(proj)} email export(s) waiting in
    <code>Correspondence</code>. Open Research Tracker on your computer to import them into Discussions.</div>` : ""}
  ${proj.summary ? `<details class="card summary" ${proj.summary.length < 240 ? "open" : ""}><summary>Summary</summary><p>${h(proj.summary)}</p></details>` : ""}

  ${SCHEMA.section_order.map((k) => {
    const ent = E[k];
    const items = sections[k];
    return `<details class="card section" id="${k}" data-key="${k}" ${open.has(k) ? "open" : ""}>
      <summary><span>${h(ent.plural)}</span><span class="count">${items.length}</span></summary>
      ${items.map((it) => k === "actions" ? actionRow(it, proj, today) : itemRow(proj, k, it, refs, today)).join("") || `<p class="muted small">None yet.</p>`}
      <a class="btn small add" href="#/p/${enc(proj.key)}/${k}/new">+ Add ${h(ent.singular.toLowerCase())}</a>
    </details>`;
  }).join("")}

  ${sredHtml}

  <section class="card" id="recent">
    <h2>Timeline</h2>
    <form id="logform" class="logform">
      <input name="text" placeholder="What did you work on?" required aria-label="Work done">
      ${activitySelect()}
      <div class="row-inline">
        <input type="date" name="date" value="${today}" aria-label="Date">
        <input type="time" name="start" aria-label="Start time">
        <input type="time" name="end" aria-label="End time">
      </div>
      <div class="row-inline">
        <input type="number" name="hours" step="0.25" min="0" placeholder="or hours" inputmode="decimal" aria-label="Hours">
        <button class="btn primary">Log</button>
        <button class="btn" type="button" id="proj-timer">Start timer</button>
      </div>
    </form>
    ${timeline.map((t) => timelineRow(t, proj.key)).join("") || `<p class="muted small">Nothing yet.</p>`}
    <a class="btn small" href="#/p/${enc(proj.key)}/timeline">Full timeline</a>
  </section>`;

  bindActionToggles();
  view.querySelectorAll("details.section").forEach((d) => d.addEventListener("toggle", () => {
    const s = new Set(lsGet("rt.open", ["actions", "hypotheses"]));
    d.open ? s.add(d.dataset.key) : s.delete(d.dataset.key);
    lsSet("rt.open", [...s]);
  }));
  const anchor = location.hash.split("#")[2];
  if (anchor) { const el = document.getElementById(anchor); if (el) { el.open = true; el.scrollIntoView(); } }

  document.getElementById("stage").onchange = async (ev) => {
    const status = ev.target.value;
    try {
      await repo.updateProject(proj, { status });
      await repo.log(proj, `Stage changed: ${proj.status} → ${status}`, "milestone");
      toast(`Stage: ${status}`);
      projectView(key);
    } catch (e) { showError(e); projectView(key); }
  };
  document.getElementById("proj-timer").onclick = () => {
    const form = document.getElementById("logform");
    startTimer(proj, form.elements.activity.value, form.elements.text.value.trim());
    form.elements.text.value = "";
  };
  document.getElementById("logform").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    let hours = parseFloat(f.get("hours"));
    const start = f.get("start"), end = f.get("end"), activity = f.get("activity");
    const span = minutesBetween(start, end);
    if ((start || end) && span === null) return toast("Enter both a start and an end time, with the end later.", { error: true });
    if (span !== null && isNaN(hours)) hours = Math.round(span / 60 * 100) / 100;
    if (activity) lsSet(LS_ACTIVITY, activity);
    try {
      await repo.log(proj, f.get("text").trim(), "work", { auto: false, when: f.get("date") || todayIso(),
        hours: isNaN(hours) || hours < 0 ? null : hours, activity, start: start || "", end: end || "" });
      toast("Logged.");
      refreshTimeFeed();
      projectView(key);
    } catch (e) { showError(e); }
  };
}

const dropboxUrl = (path, file = "") =>
  `https://www.dropbox.com/home${path.split("/").map(enc).join("/")}${file ? `?preview=${enc(file)}` : ""}`;

function sredPanel(proj, sections, timeline) {
  const year = new Date().getFullYear();
  const work = timeline.filter((t) => !t.auto && t.kind === "work" && t.date.startsWith(String(year)));
  const sum = (list) => Math.round(list.reduce((s, t) => s + (t.hours || 0), 0) * 100) / 100;
  const hours = sum(work.filter((t) => SCHEMA.sred.activities.includes(t.activity)));  // SR&ED-eligible only
  const other = sum(work.filter((t) => t.activity === NON_SRED));
  const unclassified = work.filter((t) => !t.activity).length;
  const counts = { ...Object.fromEntries(Object.entries(sections).map(([k, v]) => [k, v.length])), timeline: timeline.length };
  const docs = repo.sredDocs(proj, year);
  const folder = `${repo.sredDir(proj)}/${year}`;
  const rows = Object.entries(SCHEMA.sred.lines).map(([line, label]) => {
    const recs = Object.entries(SCHEMA.sred.section_lines).filter(([k, ls]) => ls.includes(line) && counts[k])
      .map(([k]) => `${k === "timeline" ? "Timeline entries" : E[k].plural}: ${counts[k]}`);
    const ds = docs.filter((d) => d.name.startsWith(line + " "));
    return `<div class="line"><span class="date">${line}</span><span><strong>${h(label)}</strong>
      <br><span class="muted small">${h(recs.join(" · ") || "No records yet")}</span>
      ${ds.map((d) => `<br><a class="small" href="${dropboxUrl(folder, d.name + ".pdf")}" target="_blank" rel="noopener">${h(d.name)}</a>`).join("")}</span></div>`;
  }).join("");
  const index = docs.find((d) => d.name.startsWith("SR&ED evidence index"));
  return `<section class="card" id="sred">
    <h2>SR&amp;ED evidence ${year}</h2>
    <p class="muted small">${hours ? `<strong>${hours} SR&amp;ED hours</strong> this year` : "No SR&amp;ED hours this year yet"}${
      other ? ` · ${other} h not SR&amp;ED` : ""}${
      unclassified ? ` · <span class="overdue">${unclassified} without an activity (not counted)</span>` : ""}.</p>
    ${rows}
    <p class="small">${index ? `<a href="${dropboxUrl(folder, index.name + ".pdf")}" target="_blank" rel="noopener">Evidence index ${year}</a> · ` : ""}
      <a href="${dropboxUrl(folder)}" target="_blank" rel="noopener">All documents in Dropbox ↗</a></p>
    <p class="muted small">Word and PDF documents are created by Research Tracker on your computer and appear here once synced.</p>
  </section>`;
}

function itemRow(proj, k, it, refs, today) {
  const ent = E[k];
  const meta = [];
  for (const f of ent.fields) {
    if (f.name === ent.title_field || f.type === "textarea" || f.type === "checkbox" || !it[f.name]) continue;
    if (f.type === "select") meta.push(`<span class="badge v-${h(String(it[f.name]).replace(/ /g, "-"))}">${h(it[f.name])}</span>`);
    else if (f.type === "date") {
      const due = ["due_date", "deadline", "access_expires", "ethics_expires"].includes(f.name) && it[f.name] < today;
      meta.push(`<span class="${due ? "overdue" : ""}">${h(f.label)}: ${h(it[f.name])}</span>`);
    } else if (f.type === "ref") meta.push(`<span>${h(f.label)}: ${h(short(refs[f.ref][it[f.name]] || "(deleted)", 40))}</span>`);
    else if (["authors", "year", "venue", "affiliation", "custodian"].includes(f.name)) meta.push(`<span>${h(short(it[f.name], 50))}</span>`);
  }
  const firstText = ent.fields.find((f) => f.type === "textarea" && it[f.name]);
  return `<a class="line item" id="${k}-${h(it.id)}" href="#/p/${enc(proj.key)}/${k}/${enc(it.id)}">
    <span><strong>${h(it[ent.title_field])}</strong>
    ${meta.length ? `<span class="meta small">${meta.join(" ")}</span>` : ""}
    ${firstText ? `<span class="muted small snippet">${h(short(it[firstText.name], 140))}</span>` : ""}</span></a>`;
}

function timelineRow(t, key = null) {
  const body = `<span class="date">${h(t.date)}</span>
    <span>${t.activity ? `<span class="badge">${h(t.activity)}</span> ` : ""}${h(t.text)} <span class="muted small">${
      t.start ? `${h(t.start)}${t.end ? `–${h(t.end)}` : ""} ` : ""}${t.hours ? `· ${t.hours} h ` : ""}${t.by ? `· ${h(t.by)}` : ""}${
      t.history ? " · corrected" : ""}</span></span>`;
  // Work you logged can be corrected (tap it); automatic entries can't.
  return key && !t.auto
    ? `<a class="tl k-${h(t.kind)} editable" href="#/p/${enc(key)}/timeline/${enc(t.id)}">${body}</a>`
    : `<div class="tl ${t.auto ? "auto" : ""} k-${h(t.kind)}">${body}</div>`;
}

async function timeEntryView(key, id) {
  const seq = ++routeSeq;
  const proj = await repo.project(key);
  const entry = proj && (await repo.items(proj, "timeline")).find((t) => t.id === id);
  const sessions = proj ? await repo.sessions(proj) : [];
  if (seq !== routeSeq) return;
  if (!entry || entry.auto) { toast("That entry can't be edited."); return go(`#/p/${enc(key)}`); }
  view.innerHTML = `
  <a class="back" href="#/p/${enc(key)}#recent">‹ ${h(short(proj.title, 40))}</a>
  <h1>Correct time entry</h1>
  <p class="muted small">Recorded ${h(entry.created.replace("T", " ").slice(0, 16))}${entry.by ? ` by ${h(entry.by)}` : ""}.
    Your correction is added to the entry's history, so the original stays traceable.</p>
  <form id="teform" class="card form">
    <label>What was done<input name="text" required value="${h(entry.text)}"></label>
    <label>SR&amp;ED activity${activitySelect("activity", entry.activity).replace('<option value="">SR&amp;ED activity…</option>', '<option value="">(not classified)</option>')}</label>
    <label>Date<input type="date" name="date" required value="${h(entry.date)}"></label>
    <div class="row-inline">
      <label>Start<input type="time" name="start" value="${h(entry.start)}"></label>
      <label>End<input type="time" name="end" value="${h(entry.end)}"></label>
      <label>Hours<input type="number" name="hours" step="0.01" min="0" inputmode="decimal" value="${entry.hours ?? ""}"></label>
    </div>
    <button class="btn primary big">Save correction</button>
  </form>
  ${(() => {
    const ev = fileActivity.evidenceFor(entry, sessions);
    return ev.files.length || ev.commits.length ? `<section class="card"><h2>Linked file activity</h2>
      <p class="muted small">Saved or committed during this entry (within 15 minutes either side).</p>
      ${ev.files.map((f) => `<div class="tl"><span class="date">${h(f.t.slice(11, 16))}</span><span>${h(f.path)}</span></div>`).join("")}
      ${ev.commits.map((c) => `<div class="tl"><span class="date">${h(c.t.slice(11, 16))}</span><span>commit ${h(c.hash)}: ${h(c.msg)}</span></div>`).join("")}
    </section>` : "";
  })()}
  ${entry.history ? `<section class="card"><h2>Change history</h2><p class="small history">${h(entry.history)}</p></section>` : ""}`;
  document.getElementById("teform").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = ev.target.elements;
    const start = f.start.value, end = f.end.value;
    const span = minutesBetween(start, end);
    if ((start || end) && span === null) return toast("Enter both a start and an end time, with the end later.", { error: true });
    let hours = f.hours.value === "" ? null : parseFloat(f.hours.value);
    // New times with the duration left as it was: work the duration out from the times.
    if (span !== null && (start !== (entry.start || "") || end !== (entry.end || "")) && hours === entry.hours) hours = null;
    if (span !== null && hours === null) hours = Math.round(span / 60 * 100) / 100;
    try {
      const changed = await repo.amendTimeEntry(proj, entry, {
        date: f.date.value, activity: f.activity.value, start, end, hours, text: f.text.value.trim() });
      toast(changed ? "Corrected. The change is recorded in the entry's history." : "Nothing changed.");
      refreshTimeFeed();
      go(`#/p/${enc(key)}#recent`);
    } catch (e) { showError(e); }
  };
}

async function timelineView(key) {
  const seq = ++routeSeq;
  const proj = await repo.project(key);
  if (!proj) return go("#/");
  const rows = await repo.items(proj, "timeline");
  if (seq !== routeSeq) return;
  view.innerHTML = `<a class="back" href="#/p/${enc(key)}">‹ ${h(proj.title)}</a><h1>Timeline</h1>
    <section class="card">${rows.map((t) => timelineRow(t, key)).join("") || `<p class="muted">Nothing yet.</p>`}</section>`;
}

async function refLookup(proj) {
  const out = {};
  for (const k of ["hypotheses", "collaborators", "datasets"]) {
    out[k] = {};
    for (const it of await repo.items(proj, k)) out[k][it.id] = it[E[k].title_field];
  }
  return out;
}

// ------------------------------------------------------------------ item form

async function itemView(key, ekey, id) {
  const seq = ++routeSeq;
  const proj = await repo.project(key);
  const ent = E[ekey];
  if (!proj || !ent) return go("#/");
  const isNew = id === "new";
  const item = isNew ? null : await repo.item(proj, ekey, id);
  if (!isNew && !item) { toast("That item no longer exists."); return go(`#/p/${enc(key)}`); }
  const fromNote = isNew && state.pendingNote && state.pendingNote.dest === ekey ? state.pendingNote : null;
  const values = item || (fromNote ? fromNote.values : (ekey === "discussions" ? { date: todayIso() } : {}));
  const refs = await refLookup(proj);
  if (seq !== routeSeq) return;

  view.innerHTML = `
  <a class="back" href="#/p/${enc(key)}#${ekey}">‹ ${h(short(proj.title, 40))}</a>
  <h1>${isNew ? "Add" : "Edit"} ${h(ent.singular.toLowerCase())}</h1>
  ${fromNote ? `<p class="card banner">Filing a note from your inbox. Check the details, then save.</p>` : ""}
  <form id="itemform" class="card form">
    ${ent.fields.map((f) => fieldHtml(f, values[f.name], refs)).join("")}
    <div class="row-inline">
      <button class="btn primary big">Save</button>
      <a class="btn" href="#/p/${enc(key)}#${ekey}">Cancel</a>
    </div>
    ${ekey === "papers" && values.doi ? `<p class="small"><a href="https://doi.org/${h(values.doi)}" target="_blank" rel="noopener">Open DOI ↗</a></p>` : ""}
    ${ekey === "papers" && safeUrl(values.url) ? `<p class="small"><a href="${h(safeUrl(values.url))}" target="_blank" rel="noopener">Open link ↗</a></p>` : ""}
  </form>
  ${isNew ? "" : `<button class="btn danger" id="delete">Delete</button>`}`;

  document.getElementById("itemform").onsubmit = async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const vals = {};
    const errors = [];
    for (const f of ent.fields) {
      const el = form.elements[f.name];
      if (f.type === "checkbox") { vals[f.name] = el.checked; continue; }
      let v = el.value.trim();
      if (f.type !== "textarea") v = v.replace(/\s+/g, " ");
      if (f.required && !v) errors.push(`${f.label} is required.`);
      if (f.type === "url" && v && !/^https?:\/\//i.test(v)) v = "https://" + v;
      vals[f.name] = v;
    }
    if (errors.length) return toast(errors.join(" "), { error: true });
    const btn = form.querySelector("button.primary");
    btn.disabled = true;
    try {
      if (isNew) {
        await repo.saveItem(proj, ekey, vals);
        await logAdded(proj, ekey, vals);
        if (fromNote) { await repo.consumeNote(fromNote.token); state.pendingNote = null; toast("Note filed."); return go("#/inbox"); }
      } else {
        await repo.saveItem(proj, ekey, vals, item);
        for (const sf of SCHEMA.status_fields) {
          if (sf in vals && vals[sf] !== item[sf]) {
            const nv = sf === "done" ? (vals[sf] ? "done" : "reopened") : vals[sf];
            const kind = SCHEMA.milestone_values.includes(nv) ? "milestone" : "change";
            await repo.log(proj, `${ent.singular} marked ${nv}: ${short(vals[ent.title_field], 80)}`, kind);
          }
        }
      }
      toast("Saved.");
      go(`#/p/${enc(key)}#${ekey}`);
    } catch (e) { showError(e); btn.disabled = false; if (e instanceof ConflictError) itemView(key, ekey, id); }
  };
  const del = document.getElementById("delete");
  if (del) del.onclick = async () => {
    if (!confirm(`Delete this ${ent.singular.toLowerCase()}?`)) return;
    try {
      await repo.deleteItem(item);
      await repo.log(proj, `Removed ${ent.singular.toLowerCase()}: ${short(item[ent.title_field], 80)}`);
      go(`#/p/${enc(key)}#${ekey}`);
    } catch (e) { showError(e); }
  };
}

function fieldHtml(f, v, refs) {
  v = v ?? "";
  const req = f.required ? ` <span class="req">*</span>` : "";
  const help = f.help ? `<span class="muted small">${h(f.help)}</span>` : "";
  if (f.type === "checkbox") return `<label class="check-label"><input type="checkbox" name="${f.name}" ${v ? "checked" : ""}> ${h(f.label)}</label>`;
  let input;
  if (f.type === "textarea") input = `<textarea name="${f.name}" rows="4">${h(v)}</textarea>`;
  else if (f.type === "select") input = `<select name="${f.name}">${f.choices.map((c) => `<option ${c === v ? "selected" : ""}>${h(c)}</option>`).join("")}</select>`;
  else if (f.type === "ref") input = `<select name="${f.name}"><option value="">— none —</option>${Object.entries(refs[f.ref]).map(([id, label]) => `<option value="${h(id)}" ${id === v ? "selected" : ""}>${h(short(label, 60))}</option>`).join("")}</select>`;
  else {
    const type = { date: "date", url: "url", number: "number" }[f.type] || "text";
    const extra = f.name === "email" ? ` type="email" inputmode="email"` : ` type="${type}"`;
    input = `<input name="${f.name}"${extra} value="${h(v)}" ${f.required ? "required" : ""}>`;
  }
  return `<label>${h(f.label)}${req} ${help}${input}</label>`;
}

// ------------------------------------------------------------------ edit project

async function projectEditView(key) {
  setActiveTab("home");
  const seq = ++routeSeq;
  const proj = await repo.project(key);
  if (seq !== routeSeq) return;
  if (!proj) return go("#/");
  const extra = SCHEMA.project_fields.filter((f) => f.name !== "summary");
  view.innerHTML = `
  <a class="back" href="#/p/${enc(key)}">‹ ${h(short(proj.title, 40))}</a>
  <h1>Edit project</h1>
  <form id="peditform" class="card form">
    <label>Title <span class="req">*</span><input name="title" required value="${h(proj.title)}"></label>
    <label>Summary<textarea name="summary" rows="4">${h(proj.summary)}</textarea></label>
    <label>Stage<select name="status">${SCHEMA.project_statuses.map((s) => `<option ${s === proj.status ? "selected" : ""}>${s}</option>`).join("")}</select></label>
    <label>Tags <span class="muted small">comma separated</span><input name="tags" value="${h(proj.tags)}"></label>
    <label>Started <span class="muted small">when the project began; can be before it was added to Research Tracker${
      proj.created ? ` (added ${h(proj.created.slice(0, 10))})` : ""}</span>
      <input type="date" name="started" value="${h(proj.started)}"></label>
    <label class="check-label"><input type="checkbox" name="sred" ${proj.sred ? "checked" : ""}> SR&amp;ED project</label>
    <details class="sred-fields" ${proj.sred ? "open" : ""}><summary>SR&amp;ED details (CRA T661)</summary>
      ${extra.map((f) => fieldHtml(f, proj[f.name], {})).join("")}
    </details>
    <button class="btn primary big">Save</button>
  </form>`;
  const sredBox = document.querySelector('#peditform input[name="sred"]');
  sredBox.onchange = () => { if (sredBox.checked) document.querySelector("#peditform .sred-fields").open = true; };
  document.getElementById("peditform").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = ev.target.elements;
    const title = f.title.value.replace(/\s+/g, " ").trim();
    if (!title) return;
    const changes = {
      title, summary: f.summary.value.trim(), status: f.status.value, sred: f.sred.checked,
      tags: f.tags.value.split(",").map((t) => t.trim()).filter(Boolean).join(", "),
    };
    for (const x of extra) changes[x.name] = f[x.name].value.trim();
    const started = f.started.value;
    if (started && started !== proj.started) changes.started = started;
    try {
      await repo.updateProject(proj, changes);
      if (changes.status !== proj.status) await repo.log(proj, `Stage changed: ${proj.status} → ${changes.status}`, "milestone");
      if (changes.started) await repo.log(proj, `Start date set to ${started} (was ${proj.started})`, "milestone");
      toast("Saved.");
      go(`#/p/${enc(key)}`);
    } catch (e) { showError(e); }
  };
}

// ------------------------------------------------------------------ new project

function newProjectView() {
  routeSeq++;
  setActiveTab("home");
  const pre = state.pendingNote && state.pendingNote.dest === "project" ? state.pendingNote : null;
  const v = pre ? pre.values : {};
  view.innerHTML = `
  <a class="back" href="#/">‹ All projects</a>
  <h1>New research idea</h1>
  <form id="pform" class="card form">
    <label>Title <span class="req">*</span><input name="title" required value="${h(v.title || "")}"></label>
    <label>Summary <span class="muted small">the question, why it matters</span><textarea name="summary" rows="5">${h(v.summary || "")}</textarea></label>
    <label>Stage<select name="status">${SCHEMA.project_statuses.map((s) => `<option>${s}</option>`).join("")}</select></label>
    <label>Tags <span class="muted small">comma separated</span><input name="tags"></label>
    <p class="muted small">Creates a new folder in <code>${h(repo.roots[0] || "")}</code>.</p>
    <button class="btn primary big">Create</button>
  </form>`;
  document.getElementById("pform").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    const title = f.get("title").replace(/\s+/g, " ").trim();
    if (!title) return;
    try {
      const tags = f.get("tags").split(",").map((t) => t.trim()).filter(Boolean).join(", ");
      const p = await repo.createProject({ title, summary: f.get("summary").trim(), status: f.get("status"), tags });
      if (pre) { await repo.consumeNote(pre.token); state.pendingNote = null; }
      go(`#/p/${enc(p.key)}`);
    } catch (e) { showError(e); }
  };
}

// ------------------------------------------------------------------ folder picker

function saveRoots(roots) {
  settings.roots = roots;
  lsSet(LS_SETTINGS, settings);
}

async function foldersView(path) {
  setActiveTab("settings");
  const seq = ++routeSeq;
  view.innerHTML = `<p class="muted loading">Loading folders…</p>`;
  let folders;
  try { folders = await dbx.listFolders(path); } catch (e) {
    if (e instanceof OfflineError) { view.innerHTML = `<section class="card warn">You're offline. Connect to choose folders.</section>`; return; }
    throw e;
  }
  if (seq !== routeSeq) return;
  const crumbs = path.split("/").filter(Boolean);
  const up = crumbs.length ? "/" + crumbs.slice(0, -1).join("/") : null;
  view.innerHTML = `
  <h1>Choose project folders</h1>
  <p class="muted">Tap through your Dropbox to the folder that holds your projects (one sub-folder per project), then tap <strong>Use this folder</strong>.
    If your projects are split across sub-folders (e.g. Current and Finished), open the parent and tap <strong>Use its sub-folders</strong>.</p>
  <section class="card">
    <div class="crumbs small"><a href="#/folders">Dropbox</a>${crumbs.map((c, i) => ` › <a href="#/folders?path=${enc("/" + crumbs.slice(0, i + 1).join("/"))}">${h(c)}</a>`).join("")}</div>
    ${up !== null ? `<a class="line" href="#/folders?path=${enc(up === "/" ? "" : up)}">‹ Back</a>` : ""}
    ${folders.map((f) => `<a class="line" href="#/folders?path=${enc(f.path)}"><span>📁 ${h(f.name)}</span></a>`).join("") || (path ? `<p class="muted small">No sub-folders here.</p>` :
      `<p class="small"><strong>No folders visible.</strong> The Dropbox app was probably created with “App folder” access, which only sees its own folder.
       Create a new app at dropbox.com/developers with <strong>Full Dropbox</strong> access (see the README) and use its App key.</p>`)}
  </section>
  ${path ? `<div class="pick-actions">
    <button class="btn primary big" id="usethis">Use this folder</button>
    ${folders.length ? `<button class="btn big" id="usesubs">Use its sub-folders (${folders.slice(0, 3).map((f) => h(f.name)).join(", ")}${folders.length > 3 ? "…" : ""})</button>` : ""}
  </div>` : ""}
  <p class="muted small">Currently using: ${settings.roots.map((r) => `<code>${h(r)}</code>`).join(", ")}</p>`;
  const done = async (roots, label) => {
    saveRoots(roots);
    await connect();
    toast(`Now using ${label}.`);
    go("#/");
  };
  const usethis = document.getElementById("usethis");
  if (usethis) usethis.onclick = () => done([path], path);
  const usesubs = document.getElementById("usesubs");
  if (usesubs) usesubs.onclick = () => done(folders.map((f) => f.path), `${folders.length} folders in ${path}`);
}

// ------------------------------------------------------------------ existing folders

// Folders under e.g. ".../Finished" probably hold completed work.
const defaultStage = (root) => (/finish|finaliz|conclu|complet|done|archiv|encerr|old|past/i.test(root) ? "published" : "active");

function adoptView() {
  setActiveTab("home");
  routeSeq++;
  const folders = repo.candidateFolders();
  const roots = [...new Set(folders.map((f) => f.root))];
  view.innerHTML = `
  <a class="back" href="#/">‹ All projects</a>
  <h1>Add existing folders</h1>
  <p class="muted">Tick the folders to track as projects. Each gets one small file, <code>project.md</code>.
    Nothing else in the folder is moved, renamed or changed. You can add notes, papers and actions to it afterwards.</p>
  ${folders.length ? `<form id="adoptform">
    ${roots.map((r, ri) => `<section class="card">
      <h2>${h(r)}</h2>
      <label>Stage for these <select name="stage-${ri}">${SCHEMA.project_statuses.map((s) => `<option ${s === defaultStage(r) ? "selected" : ""}>${s}</option>`).join("")}</select></label>
      <label class="check-label"><input type="checkbox" class="all" data-ri="${ri}"> <strong>Select all</strong></label>
      ${folders.map((f, i) => f.root === r ? `<label class="check-label folder"><input type="checkbox" name="f" value="${i}" data-ri="${ri}"> ${h(f.name)}</label>` : "").join("")}
    </section>`).join("")}
    <button class="btn primary big" id="adoptbtn" disabled>Add selected</button>
  </form>` : `<section class="card"><p class="muted">Every folder in your project folders is already a project.</p></section>`}`;
  const form = document.getElementById("adoptform");
  if (!form) return;
  const btn = document.getElementById("adoptbtn");
  const update = () => {
    const n = form.querySelectorAll('input[name="f"]:checked').length;
    btn.disabled = !n;
    btn.textContent = n ? `Add ${n} folder${n > 1 ? "s" : ""}` : "Add selected";
  };
  form.querySelectorAll("input.all").forEach((a) => (a.onchange = () => {
    form.querySelectorAll(`input[name="f"][data-ri="${a.dataset.ri}"]`).forEach((c) => (c.checked = a.checked));
    update();
  }));
  form.querySelectorAll('input[name="f"]').forEach((c) => (c.onchange = update));
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const chosen = [...form.querySelectorAll('input[name="f"]:checked')];
    btn.disabled = true;
    let done = 0;
    try {
      for (const c of chosen) {
        const stage = form.elements[`stage-${c.dataset.ri}`].value;
        await repo.adoptFolder(folders[Number(c.value)], stage);
        btn.textContent = `Adding… ${++done}/${chosen.length}`;
      }
      toast(`Added ${done} project${done > 1 ? "s" : ""}.`);
      go("#/");
    } catch (e) { showError(e); adoptView(); }
  };
}

// ------------------------------------------------------------------ inbox

const FILE_AS = [
  ["actions", "Next action / question"], ["log", "Timeline: work done"], ["discussions", "Discussion"],
  ["papers", "Paper"], ["hypotheses", "Hypothesis"], ["analyses", "Analysis"], ["datasets", "Dataset"],
  ["collaborators", "Collaborator"], ["opportunities", "Venue or grant"], ["project", "New research idea"],
];

async function inboxView() {
  setActiveTab("inbox");
  const seq = ++routeSeq;
  const [notes, projects] = await Promise.all([repo.notes(), repo.projects()]);
  if (seq !== routeSeq) return;
  projects.sort((a, b) => a.title.localeCompare(b.title));
  view.innerHTML = `<h1>Inbox</h1>
  <p class="muted">Notes saved as text files in an <code>Inbox</code> folder in Dropbox, e.g. from another notes app or the Dropbox app. File each into a project.</p>
  ${notes.map((n, i) => `
    <section class="card note">
      <strong>${h(n.title || "(untitled)")}</strong>
      <div class="muted small">${h(n.date)} · ${n.project ? `in ${h(n.project.key)}` : "main inbox"}</div>
      ${n.body ? `<p class="snippet">${h(n.body)}</p>` : ""}
      <select class="dest" data-i="${i}" aria-label="File as">${FILE_AS.map(([k, l]) => `<option value="${k}" ${k === (n.dest || "actions") ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select class="proj" data-i="${i}" aria-label="Project">
        ${n.project ? "" : `<option value="">Choose project…</option>`}
        ${projects.map((p) => `<option value="${h(p.key)}" ${n.project && n.project.key === p.key ? "selected" : ""}>${h(short(p.title, 40))}</option>`).join("")}
      </select>
      <div class="row-inline"><button class="btn primary file" data-i="${i}">File</button><button class="btn danger small discard" data-i="${i}">Delete</button></div>
    </section>`).join("") || `<section class="card"><p class="muted">Inbox is empty. Use the box on the home screen to capture notes straight into a project.</p></section>`}`;

  view.querySelectorAll("button.file").forEach((b) => (b.onclick = async () => {
    const n = notes[b.dataset.i];
    const dest = view.querySelector(`.dest[data-i="${b.dataset.i}"]`).value;
    const key = view.querySelector(`.proj[data-i="${b.dataset.i}"]`).value;
    const note = { ...n, date: n.date };
    if (dest === "project") { state.pendingNote = { dest, token: n.token, values: prefill(note, dest) }; return go("#/new-project"); }
    if (!key) return toast("Choose a project.", { error: true });
    const proj = await repo.project(key);
    try {
      if (dest === "log") {
        await repo.log(proj, n.title + (n.body ? `: ${n.body}` : ""), "work", { auto: false, when: n.date });
        await repo.consumeNote(n.token);
        toast(`Logged in ${proj.title}.`);
        return inboxView();
      }
      state.pendingNote = { dest, token: n.token, values: prefill(note, dest) };
      go(`#/p/${enc(key)}/${dest}/new`);
    } catch (e) { showError(e); }
  }));
  view.querySelectorAll("button.discard").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this note?")) return;
    try { await repo.consumeNote(notes[b.dataset.i].token); inboxView(); } catch (e) { showError(e); }
  }));
}

// ------------------------------------------------------------------ search

async function searchView(q) {
  setActiveTab("search");
  const seq = ++routeSeq;
  view.innerHTML = `<h1>Search</h1>
    <form id="sform"><input type="search" name="q" value="${h(q)}" placeholder="Ideas, papers, people, notes…" autofocus></form>
    <div id="results">${q ? `<p class="muted">Searching…</p>` : ""}</div>`;
  document.getElementById("sform").onsubmit = (ev) => { ev.preventDefault(); go(`#/search?q=${enc(new FormData(ev.target).get("q"))}`); };
  if (!q) return;
  const needle = q.toLowerCase();
  const results = [];
  for (const p of await repo.projects()) {
    if (`${p.title} ${p.summary} ${p.tags}`.toLowerCase().includes(needle)) results.push(["Project", p.title, `#/p/${enc(p.key)}`, ""]);
    for (const k of SCHEMA.section_order) {
      const ent = E[k];
      const cols = ent.fields.filter((f) => f.type === "text" || f.type === "textarea").map((f) => f.name);
      for (const it of await repo.items(p, k)) {
        if (cols.some((c) => String(it[c] || "").toLowerCase().includes(needle))) {
          results.push([ent.singular, it[ent.title_field], `#/p/${enc(p.key)}/${k}/${enc(it.id)}`, p.title]);
        }
      }
    }
  }
  if (seq !== routeSeq) return;
  document.getElementById("results").innerHTML = results.length
    ? `<section class="card">${results.map(([kind, title, link, ptitle]) => `<a class="line" href="${link}"><span><span class="badge">${h(kind)}</span> ${h(short(title, 90))}${ptitle ? `<br><span class="muted small">${h(ptitle)}</span>` : ""}</span></a>`).join("")}</section>`
    : `<p class="muted">No matches.</p>`;
}

// ------------------------------------------------------------------ settings

function settingsView() {
  routeSeq++;
  setActiveTab("settings");
  const setupUrl = `${redirectUri()}#/setup?key=${enc(settings.appKey)}&roots=${enc(settings.roots.join("|"))}`;
  view.innerHTML = `<h1>Settings</h1>
  <form id="setform" class="card form">
    <label>Your name <span class="muted small">shown on timeline entries</span><input name="name" value="${h(settings.name)}"></label>
    <label>Project folders in Dropbox <span class="muted small">one per line, e.g. /Research Projects. New projects go in the first.</span>
      <textarea name="roots" rows="3" autocapitalize="off" spellcheck="false">${h(settings.roots.join("\n"))}</textarea></label>
    <div class="row-inline"><button class="btn primary">Save</button><a class="btn" href="#/folders">Choose folders…</a></div>
  </form>
  <section class="card">
    <h2>Sync</h2>
    <p class="muted small">${repo.lastSync ? `Last synced ${new Date(repo.lastSync).toLocaleString()}.` : "Not synced yet."} ${repo.pending ? `${repo.pending} change(s) waiting to upload.` : ""}</p>
    <button class="btn" id="syncnow">Sync now</button>
  </section>
  <section class="card" id="outlook">
    <h2>Your time in Outlook</h2>
    ${(() => {
      const path = `${repo.roots[0] || ""}/${FEED}`;
      const exists = repo.entries.has(path.toLowerCase());
      return `<p class="small">Calendar file: <code>${h(path)}</code><br>
        <span class="${exists ? "" : "overdue"}">${exists ? "It exists and updates whenever you log time." : "Not created yet."}</span></p>
        <div class="row-inline"><button class="btn ${exists ? "" : "primary"}" id="makefeed">${exists ? "Update now" : "Create it now"}</button>
        ${exists ? `<a class="btn" href="${dropboxUrl(repo.roots[0])}" target="_blank" rel="noopener">Show in Dropbox ↗</a>` : ""}</div>
        <p class="muted small">To see it in Outlook: in Dropbox, share the file (Copy link), change <code>dl=0</code> at the end
          of the link to <code>dl=1</code>, then in Outlook on the web choose Calendar › Add calendar › Subscribe from web.</p>`;
    })()}
  </section>
  <section class="card">
    <h2>Set up another device</h2>
    <p class="muted small">Open this link on another phone or tablet (yours or a collaborator's) to fill in these settings. It contains your app key and folder names, not your Dropbox password or files.</p>
    <input readonly value="${h(setupUrl)}" id="setupurl"><button class="btn small" id="copy">Copy link</button>
  </section>
  <section class="card">
    <button class="btn" id="clearcache">Clear data cached on this device</button>
    <button class="btn danger" id="signout">Sign out of Dropbox</button>
  </section>
  <p class="muted small">App version ${h(APP_VERSION)}</p>`;
  document.getElementById("setform").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    settings.name = f.get("name").trim();
    settings.roots = f.get("roots").split("\n").map((r) => r.trim()).filter(Boolean).map((r) => (r.startsWith("/") ? r : "/" + r));
    if (!settings.roots.length) settings.roots = DEFAULT_ROOTS;
    lsSet(LS_SETTINGS, settings);
    await connect();
    toast("Saved.");
    go("#/");
  };
  document.getElementById("makefeed").onclick = async (ev) => {
    ev.currentTarget.disabled = true;
    try {
      const written = await repo.writeTimeFeed();
      toast(written ? "Time calendar saved to Dropbox." : "Already up to date.");
      settingsView();
    } catch (e) { showError(e); }
  };
  document.getElementById("syncnow").onclick = () => repo.sync().then(() => { toast("Synced."); settingsView(); }).catch(showError);
  document.getElementById("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(setupUrl); toast("Link copied."); }
    catch { document.getElementById("setupurl").select(); }
  };
  document.getElementById("clearcache").onclick = async () => {
    if (repo.pending && !confirm(`${repo.pending} change(s) haven't reached Dropbox yet and would be lost. Clear anyway?`)) return;
    await repo.clearCache();
    await connect();
    toast("Cache cleared.");
    go("#/");
  };
  document.getElementById("signout").onclick = async () => {
    if (repo.pending && !confirm(`${repo.pending} change(s) haven't reached Dropbox yet and would be lost. Sign out anyway?`)) return;
    await repo.clearCache();
    dbx.signOut();
    repo = null;
    renderStatus();
    go("#/");
  };
}

start().catch(showError);
