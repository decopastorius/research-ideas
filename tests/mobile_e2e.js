// End-to-end test of the phone app against a simulated Dropbox backed by a real folder.
// Run by tests/test_mobile.py:  node tests/mobile_e2e.js <mobile dir> <dropbox dir> <screenshot dir>
const { chromium, devices } = require("playwright");
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const [MOBILE, DBX, SHOTS] = process.argv.slice(2);
const APP = "https://app.test/";
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
  ".png": "image/png", ".webmanifest": "application/manifest+json" };
const CORS = { "access-control-allow-origin": "*", "access-control-allow-headers": "*",
  "access-control-allow-methods": "POST, GET, OPTIONS", "access-control-expose-headers": "*" };

let offline = false;
const listed = []; // every folder listing the app asked for
let tokenMode = "ok";
let lastChallenge = null; // PKCE: the verifier sent at the end must match the challenge sent at the start // "busy": token renewal fails temporarily; "revoked": the user disconnected the app
const calls = [];
const disk = (p) => path.join(DBX, ...p.split("/").filter(Boolean));
const rev = (file) => crypto.createHash("sha1").update(fs.readFileSync(file)).digest("hex").slice(0, 16);
const meta = (display, full) => {
  const st = fs.statSync(full);
  return st.isDirectory()
    ? { ".tag": "folder", name: path.basename(full), path_display: display, path_lower: display.toLowerCase() }
    : { ".tag": "file", name: path.basename(full), path_display: display, path_lower: display.toLowerCase(),
        rev: rev(full), server_modified: st.mtime.toISOString().replace(/\.\d+Z$/, "Z"),
        client_modified: st.mtime.toISOString().replace(/\.\d+Z$/, "Z"), size: st.size };
};
const err = (summary) => ({ status: 409, headers: { ...CORS, "content-type": "application/json" },
  body: JSON.stringify({ error_summary: summary, error: {} }) });
const ok = (obj) => ({ status: 200, headers: { ...CORS, "content-type": "application/json" }, body: JSON.stringify(obj) });

function walk(display, full, out, recursive = true) {
  for (const name of fs.readdirSync(full)) {
    const d = `${display}/${name}`, f = path.join(full, name);
    out.push(meta(d, f));
    if (recursive && fs.statSync(f).isDirectory()) walk(d, f, out);
  }
}

async function dropbox(route) {
  const req = route.request();
  if (req.method() === "OPTIONS") return route.fulfill({ status: 200, headers: CORS });
  if (offline) return route.abort("internetdisconnected");
  const url = new URL(req.url());
  const ep = url.pathname;
  const arg = req.headers()["dropbox-api-arg"] ? JSON.parse(req.headers()["dropbox-api-arg"]) : null;
  calls.push(ep);
  if (ep === "/oauth2/token") {
    const p = new URLSearchParams(req.postData());
    const verifierOk = (v) => crypto.createHash("sha256").update(v || "").digest("base64url") === lastChallenge;
    if (p.get("grant_type") === "authorization_code" && (p.get("code") !== "TESTCODE" || !verifierOk(p.get("code_verifier")))) {
      return route.fulfill({ status: 400, headers: CORS, body: JSON.stringify({ error_description: "bad code" }) });
    }
    if (p.get("grant_type") === "refresh_token" && tokenMode === "busy") return route.fulfill({ status: 503, headers: CORS, body: "busy" });
    if (p.get("grant_type") === "refresh_token" && tokenMode === "revoked") {
      return route.fulfill({ status: 400, headers: CORS, body: JSON.stringify({ error: "invalid_grant", error_description: "refresh token is invalid or revoked" }) });
    }
    return route.fulfill(ok({ access_token: "AT", expires_in: 14400, refresh_token: "RT", account_id: "acc" }));
  }
  if (req.headers()["authorization"] !== "Bearer AT") return route.fulfill({ status: 401, headers: CORS, body: "unauthorized" });
  if (ep === "/2/users/get_current_account") return route.fulfill(ok({ name: { display_name: "Phone User" } }));
  if (ep === "/2/auth/token/revoke") return route.fulfill(ok({}));
  if (ep === "/2/files/list_folder") {
    const { path: p, recursive } = JSON.parse(req.postData());
    listed.push({ path: p, recursive });
    if (!fs.existsSync(disk(p))) return route.fulfill(err("path/not_found/"));
    const entries = [];
    walk(p, disk(p), entries, recursive !== false);
    return route.fulfill(ok({ entries, cursor: "c", has_more: false }));
  }
  if (ep === "/2/files/download") {
    const f = disk(arg.path);
    if (!fs.existsSync(f)) return route.fulfill(err("path/not_found/"));
    return route.fulfill({ status: 200, headers: { ...CORS, "content-type": "application/octet-stream" }, body: fs.readFileSync(f) });
  }
  if (ep === "/2/files/upload") {
    const f = disk(arg.path);
    const exists = fs.existsSync(f);
    const mode = arg.mode;
    if (mode === "add" && exists) return route.fulfill(err("path/conflict/file/"));
    if (mode[".tag"] === "update" && (!exists || rev(f) !== mode.update)) return route.fulfill(err("path/conflict/file/"));
    fs.mkdirSync(path.dirname(f), { recursive: true });
    fs.writeFileSync(f, req.postDataBuffer());
    if (arg.client_modified) { const t = new Date(arg.client_modified); fs.utimesSync(f, t, t); }
    return route.fulfill(ok(meta(arg.path, f)));
  }
  if (ep === "/2/files/create_folder_v2") {
    const { path: p } = JSON.parse(req.postData());
    if (fs.existsSync(disk(p))) return route.fulfill(err("path/conflict/folder/"));
    fs.mkdirSync(disk(p), { recursive: true });
    return route.fulfill(ok({ metadata: meta(p, disk(p)) }));
  }
  if (ep === "/2/files/copy_v2") {
    const { from_path: from, to_path: to } = JSON.parse(req.postData());
    if (!fs.existsSync(disk(from))) return route.fulfill(err("from_lookup/not_found/"));
    if (fs.existsSync(disk(to))) return route.fulfill(err("to/conflict/file/"));
    fs.mkdirSync(path.dirname(disk(to)), { recursive: true });
    fs.cpSync(disk(from), disk(to), { recursive: true, preserveTimestamps: true });
    return route.fulfill(ok({ metadata: meta(to, disk(to)) }));
  }
  if (ep === "/2/files/delete_v2") {
    const { path: p } = JSON.parse(req.postData());
    if (!fs.existsSync(disk(p))) return route.fulfill(err("path_lookup/not_found/"));
    fs.rmSync(disk(p), { recursive: true });
    return route.fulfill(ok({ metadata: {} }));
  }
  return route.fulfill({ status: 404, headers: CORS, body: "unknown endpoint " + ep });
}

function check(cond, msg) { if (!cond) throw new Error("FAILED: " + msg); console.log("ok - " + msg); }
const files = (rel) => fs.existsSync(disk(rel)) ? fs.readdirSync(disk(rel)).filter((n) => n.endsWith(".md")) : [];
const read = (rel) => fs.readFileSync(disk(rel), "utf8");

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ ...devices["iPhone 13"], serviceWorkers: "block" });
  await ctx.route("https://app.test/**", (route) => {
    let p = new URL(route.request().url()).pathname.replace(/^\//, "") || "index.html";
    if (p === "config.js") {
      // Test the path where the app key is typed in, independent of the key built into config.js.
      return route.fulfill({ status: 200, headers: { "content-type": "text/javascript" },
        body: 'export const DROPBOX_APP_KEY = ""; export const APP_VERSION = "test"; export const DEFAULT_ROOTS = ["/Research Projects"];' });
    }
    const f = path.join(MOBILE, p);
    if (!fs.existsSync(f)) return route.fulfill({ status: 404, body: "not found" });
    route.fulfill({ status: 200, headers: { "content-type": TYPES[path.extname(f)] || "text/plain" }, body: fs.readFileSync(f) });
  });
  await ctx.route("https://*.dropboxapi.com/**", dropbox);
  await ctx.route("https://www.dropbox.com/oauth2/authorize**", (route) => {
    const u = new URL(route.request().url());
    lastChallenge = u.searchParams.get("code_challenge");
    check(u.searchParams.get("code_challenge_method") === "S256" && u.searchParams.get("token_access_type") === "offline",
      "authorize URL uses PKCE with offline access");
    if (!u.searchParams.get("redirect_uri")) {
      return route.fulfill({ status: 200, headers: { "content-type": "text/html" }, body: "<p>Your code: TESTCODE</p>" });
    }
    const back = `${u.searchParams.get("redirect_uri")}?code=TESTCODE&state=${u.searchParams.get("state")}`;
    // A redirect from a mocked response isn't re-routed, so navigate back from a page instead.
    route.fulfill({ status: 200, headers: { "content-type": "text/html" }, body: `<script>location.replace(${JSON.stringify(back)})</script>` });
  });
  const page = await ctx.newPage();
  const errors = (globalThis.__errors = []);
  page.on("pageerror", (e) => errors.push(String(e)));
  // Network failures are logged by the browser on purpose here (offline, conflicts); only count script errors.
  page.on("console", (m) => { if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text()); });
  page.on("requestfailed", (r) => { if (!offline) errors.push("request failed: " + r.url() + " " + (r.failure() || {}).errorText); });
  const shot = (name) => page.screenshot({ path: path.join(SHOTS, name + ".png"), fullPage: true });
  const capSaved = () => page.waitForFunction(() => { const t = document.querySelector("#cap-text"); return t && !t.value; }, null, { timeout: 8000 });
  const toast = async (text) => page.locator(".toast.show", { hasText: text }).waitFor({ timeout: 5000 });

  // 1. Sign in
  await page.goto(APP);
  await page.fill("#appkey", "testkey");
  await page.locator("#appkey").blur();
  // The link must be ready *before* the tap: iPhone blocks windows opened after waiting.
  await page.locator('#signin[href^="https://www.dropbox.com/oauth2/authorize"]').waitFor({ state: "attached" });
  check(true, "sign-in link is prepared before it's tapped");
  await shot("m-welcome");
  await page.click("#signin");
  await page.locator(".capture").waitFor();
  check(await page.locator("text=Statin use and dementia").count() > 0, "signed in and seeded project is listed");
  check(await page.locator("text=Renew REB approval").count() === 1, "seeded next action on home screen");
  check(await page.locator(".banner", { hasText: "1 note" }).count() === 1, "inbox banner shows the seeded note");
  await page.locator("#sync-status", { hasText: "Synced" }).waitFor();
  await shot("m-home");

  const proj = "/Research Projects/statin-use-and-dementia-risk";

  // 2. Quick capture: a to-do, detected from the prefix
  await page.fill("#cap-text", "todo: email Maria about the lag");
  check(await page.locator('.chip.on[data-id="actions"]').count() === 1, "typing 'todo:' selects To do");
  await page.click("#cap-save");
  await capSaved();
  check(files(`${proj}/actions`).some((n) => read(`${proj}/actions/${n}`).includes("text: email Maria about the lag")), "to-do written to Dropbox");

  // 3. Quick capture: a discussion with body
  await page.fill("#cap-text", "met: Coffee with Maria\nShe suggests a 1-year lag.");
  check(await page.locator('.chip.on[data-id="discussions"]').count() === 1, "typing 'met:' selects Discussion");
  await page.click("#cap-save");
  await capSaved();
  const disc = files(`${proj}/discussions`).map((n) => read(`${proj}/discussions/${n}`)).join("\n");
  check(disc.includes("topic: Coffee with Maria") && disc.includes("## What was discussed\nShe suggests a 1-year lag."), "discussion written with body");

  // 4. Quick capture: a new idea becomes a project
  await page.fill("#cap-text", "idea: Deprescribing and falls\nUse long-term care data.");
  await page.click("#cap-save");
  await capSaved();
  check(fs.existsSync(disk("/Research Projects/deprescribing-and-falls/project.md")), "new idea created as a project folder");

  // 5. Tick an action on the home screen
  await page.goto(APP + "#/");
  await page.locator(".action", { hasText: "Renew REB approval" }).locator("button.check").click();
  await page.locator(".action.done", { hasText: "Renew REB approval" }).waitFor();
  check(files(`${proj}/actions`).some((n) => read(`${proj}/actions/${n}`).includes("done: yes")), "ticked action saved as done");

  // 6. Edit a hypothesis status in the project view
  await page.goto(APP + "#/p/statin-use-and-dementia-risk");
  await page.locator(".banner", { hasText: "1 email export(s) waiting" }).waitFor({ timeout: 8000 });
  check(true, "phone shows email exports waiting for the computer");
  await page.locator("details#hypotheses a.item").first().click();
  await page.selectOption('select[name="status"]', "supported");
  await shot("m-form");
  await page.click("#itemform button.primary");
  await page.waitForURL(/statin-use-and-dementia-risk#hypotheses$/);
  await page.locator("details#hypotheses .badge", { hasText: "supported" }).waitFor();
  await shot("m-project");
  const tl = files(`${proj}/timeline`).map((n) => read(`${proj}/timeline/${n}`)).join("\n");
  check(tl.includes("Hypothesis marked supported") && tl.includes("by: Phone User"), "status change logged on the timeline");

  // 7. File an inbox note as a paper
  await page.goto(APP + "#/inbox");
  await page.locator(".note", { hasText: "10.1001/jamaneurol.2022.0123" }).waitFor();
  await page.selectOption(".note .proj", "statin-use-and-dementia-risk");
  await page.click(".note button.file");
  await page.locator('input[name="doi"]').waitFor();
  check(await page.inputValue('input[name="doi"]') === "10.1001/jamaneurol.2022.0123", "DOI pre-filled from the note");
  check((await page.inputValue('textarea[name="notes"]')).includes("Recommended by Maria"), "note body pre-filled");
  await page.fill('input[name="title"]', "Statins and cognitive decline");
  await page.click("#itemform button.primary");
  await page.waitForURL(/#\/inbox/);
  check(!fs.existsSync(disk("/Research Projects/Inbox/Text file.txt")), "filed note removed from the inbox");
  check(files(`${proj}/papers`).some((n) => read(`${proj}/papers/${n}`).includes("doi: 10.1001/jamaneurol.2022.0123")), "paper saved");

  // 8. Offline: capture is queued, then synced when back online
  offline = true;
  await page.goto(APP + "#/");
  await page.fill("#cap-text", "did: drafted methods section");
  await page.click("#cap-save");
  await capSaved();
  await page.locator("#sync-status", { hasText: "waiting" }).waitFor();
  check(!fs.readdirSync(disk(`${proj}/timeline`)).some((n) => read(`${proj}/timeline/${n}`).includes("drafted methods")), "nothing uploaded while offline");

  // ...and an offline edit to a paper someone else also changes meanwhile
  await page.goto(APP + "#/p/statin-use-and-dementia-risk/papers/20261101-090000-aaaa");
  await page.fill('textarea[name="notes"]', "Phone notes");
  await page.click("#itemform button.primary");
  await page.waitForURL(/#papers$/);
  await shot("m-offline");
  const paperFile = `${proj}/papers/20261101-090000-aaaa-statins-review.md`;
  fs.writeFileSync(disk(paperFile), read(paperFile).replace("relevance: high", "relevance: low"));

  offline = false;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.locator("#sync-status", { hasText: "Synced" }).waitFor({ timeout: 10000 });
  check(fs.readdirSync(disk(`${proj}/timeline`)).some((n) => read(`${proj}/timeline/${n}`).includes("drafted methods")), "queued work log synced when back online");
  check(fs.readdirSync(disk(`${proj}/papers`)).some((n) => n.includes("(phone conflicted copy")), "conflicting offline edit kept as a conflicted copy");
  check(read(paperFile).includes("relevance: low"), "the other person's edit was not overwritten");

  // 9. Search
  await page.goto(APP + "#/search?q=lag");
  await page.locator("#results .line").first().waitFor();
  check(await page.locator("#results .line", { hasText: "Coffee with Maria" }).count() === 1, "search finds the discussion");

  // 9a. SR&ED: mark the project, log timed work with an activity, use the timer
  await page.goto(APP + "#/p/statin-use-and-dementia-risk/edit");
  await page.check('input[name="sred"]');
  await page.fill('textarea[name="uncertainty"]', "Whether target trial emulation removes immortal time bias.");
  await page.click("#peditform button.primary");
  await page.locator("#sred").waitFor();
  check(await page.locator("#sred h2", { hasText: "SR&ED evidence" }).count() === 1, "SR&ED panel shown once the project is marked");
  await page.fill('#logform input[name="text"]', "Ran sensitivity analysis");
  await page.selectOption('#logform select[name="activity"]', "Data Analysis");
  await page.fill('#logform input[name="start"]', "09:00");
  await page.fill('#logform input[name="end"]', "11:30");
  await page.click("#logform button.primary");
  await page.locator(".tl", { hasText: "Ran sensitivity analysis" }).waitFor();
  check(await page.locator(".tl", { hasText: "09:00–11:30" }).count() === 1, "timed work entry shows its times");
  await shot("m-sred");

  await page.goto(APP + "#/");
  await page.selectOption("#track-project", "statin-use-and-dementia-risk");
  await page.click("#track-start");
  await page.locator(".sheet").waitFor();
  check(await page.locator("#timer:not([hidden])").count() === 1, "the clock starts as soon as Start is tapped");
  check(await page.locator(".activity-grid .chip", { hasText: "Not SR&ED" }).count() === 1, "activity choices include Not SR&ED");
  await page.fill("#sheet-note", "Protocol revisions");
  await shot("m-sheet");
  await page.locator(".activity-grid .chip", { hasText: "Study Design" }).click();
  await page.click("#sheet-ok");
  await page.locator("#timer .badge", { hasText: "Study Design" }).waitFor();
  // The timer is shared through Dropbox; pretend it has been running for 90 minutes, then stop it.
  const timerFile = "/Research Projects/_Running timer.json";
  for (let i = 0; i < 40 && !(fs.existsSync(disk(timerFile)) && read(timerFile).includes("Protocol revisions")); i++) {
    await page.waitForTimeout(250);
  }
  check(JSON.parse(read(timerFile)).note === "Protocol revisions", "the running timer is saved to Dropbox for other devices");
  const shared = JSON.parse(read(timerFile));
  shared.started = new Date(Date.now() - 90 * 60000).toISOString();
  fs.writeFileSync(disk(timerFile), JSON.stringify(shared));
  await page.reload();
  await page.locator("#timer:not([hidden])", { hasText: "1h 30m" }).waitFor();
  check(true, "timer survives reopening the app and shows elapsed time");
  await shot("m-timer");
  await page.click("#timer-stop");
  await page.locator(".toast.show a", { hasText: "Edit" }).waitFor();
  check(!fs.existsSync(disk(timerFile)), "stopping clears the shared timer");
  check(true, "after stopping, the confirmation links to the new entry");
  await page.goto(APP + "#/");
  await page.locator("#time-today", { hasText: "Protocol revisions" }).waitFor();
  await shot("m-home-time");
  check(true, "home screen lists today's time entries");

  // A timer started on the computer shows on the phone and can be stopped here.
  fs.writeFileSync(disk(timerFile), JSON.stringify({ key: "statin-use-and-dementia-risk", title: "Statin use and dementia risk",
    activity: "Testing", note: "Desktop session", started: new Date(Date.now() - 20 * 60000).toISOString() }));
  await page.reload();
  await page.locator("#timer:not([hidden])", { hasText: "Desktop session" }).waitFor();
  check(true, "a timer started on the computer shows on the phone");
  await page.click("#timer-stop");
  await page.locator(".toast.show a", { hasText: "Edit" }).waitFor();
  check(!fs.existsSync(disk(timerFile)), "and can be stopped from the phone");
  await page.goto(APP + "#/");

  // Start, choosing the activity: Not SR&ED.
  await page.click("#track-start");
  await page.locator(".sheet").waitFor();
  await page.fill("#sheet-note", "Department meeting");
  await page.locator(".activity-grid .chip", { hasText: "Not SR&ED" }).click();
  await page.click("#sheet-ok");
  await page.locator("#timer .badge", { hasText: "Not SR&ED" }).waitFor();
  await page.click("#timer-stop");
  await page.locator("#timer[hidden]").waitFor({ state: "attached" });
  // Start without choosing ("Decide for me"): Stop just stops; the activity is suggested later.
  await page.locator("#track-start:not([disabled])").waitFor();  // Start is back straight away
  await page.click("#track-start");
  await page.locator(".sheet").waitFor();
  await page.fill("#sheet-note", "Reading papers");
  await page.click("#sheet-later");
  await page.locator("#timer .badge", { hasText: "decided for you" }).waitFor();
  await page.click("#timer-stop");
  await page.locator("#timer[hidden]").waitFor({ state: "attached" });
  check(await page.evaluate(() => localStorage.getItem("rt.timer")) === null, "stopping the timer logs the time");
  const feed = disk("/Research Projects/_Time tracking.ics");
  for (let i = 0; i < 40 && !(fs.existsSync(feed) && read("/Research Projects/_Time tracking.ics").includes("Protocol revisions")); i++) {
    await page.waitForTimeout(250);
  }
  check(fs.existsSync(feed) && read("/Research Projects/_Time tracking.ics").includes("Statin use and dementia risk: Study Design"),
    "timer entries are written to the Outlook time calendar");

  // Correct a time entry: give the earlier unclassified-looking entry a different activity
  await page.goto(APP + "#/p/statin-use-and-dementia-risk");
  await page.locator("a.tl.editable", { hasText: "Ran sensitivity analysis" }).click();
  await page.locator("#teform").waitFor();
  await page.selectOption('#teform select[name="activity"]', "Testing");
  await page.fill('#teform input[name="end"]', "12:00");
  await page.fill('#teform input[name="hours"]', "");
  await page.click("#teform button.primary");
  await page.locator("a.tl.editable", { hasText: "corrected" }).first().waitFor();
  check(true, "a time entry can be corrected on the phone");

  // File activity: linked evidence on a time entry, and prompts for work with no time entry
  await page.goto(APP + "#/p/statin-use-and-dementia-risk");
  await page.locator("a.tl.editable", { hasText: "Ran sensitivity analysis" }).click();
  await page.locator("h2", { hasText: "Linked file activity" }).waitFor();
  check(await page.locator(".tl", { hasText: "commit abc123: Sensitivity runs" }).count() === 1
    && await page.locator(".tl", { hasText: "code/a.R" }).count() === 1, "a time entry shows the files and commits made during it");
  await page.goto(APP + "#/");
  await page.locator("#unlogged .session-row").first().waitFor();
  check(await page.locator("#unlogged .session-row").count() === 2, "work without a time entry is listed (twice)");
  await shot("m-unlogged");
  const yRow = page.locator("#unlogged .session-row", { hasText: "draft.docx" });
  await yRow.locator("[data-log]").click();
  await page.locator(".sheet").waitFor();
  await page.locator(".activity-grid .chip", { hasText: "Conclusions" }).click();
  await page.click("#sheet-ok");
  await page.locator("#unlogged .session-row", { hasText: "draft.docx" }).waitFor({ state: "detached" });
  await page.locator("#unlogged .session-row [data-dismiss]").first().click();
  await page.locator("#unlogged").waitFor({ state: "detached" });
  check(true, "unlogged work can be logged with an activity, or dismissed");

  // Settings shows where the Outlook time calendar is, and can create it on demand
  await page.goto(APP + "#/settings");
  await page.locator("#outlook", { hasText: "_Time tracking.ics" }).waitFor();
  check(await page.locator("#outlook", { hasText: "It exists" }).count() === 1, "Settings shows the time calendar file");

  // 9b. Point the app at existing folders (/Projetos/Current + /Finished) and add old projects
  await page.goto(APP + "#/folders");
  await page.locator(".line", { hasText: "Projetos" }).click();
  await page.locator("#usesubs").waitFor();
  await shot("m-folders");
  await page.click("#usesubs");
  await page.locator(".capture").waitFor();
  check(await page.evaluate(() => JSON.stringify(JSON.parse(localStorage.getItem("rt.settings")).roots)) === '["/Projetos/Current","/Projetos/Finished"]',
    "folder picker saves Current and Finished as project folders");
  await page.locator('a[href="#/adopt"]', { hasText: "(2)" }).click();
  await page.locator("#adoptform").waitFor();
  check(await page.locator('select[name="stage-1"]').inputValue() === "published", "Finished folders default to 'published'");
  await page.locator("input.all").first().check();
  await page.locator("input.all").nth(1).check();
  await shot("m-adopt");
  await page.click("#adoptbtn");
  await page.locator(".line", { hasText: "Old cohort study" }).waitFor();
  check(fs.existsSync(disk("/Projetos/Current/Old cohort study/project.md")), "old project adopted with a project.md");
  check(read("/Projetos/Current/Old cohort study/data.csv") === "a,b\n", "old project's own files untouched");
  check(!listed.some((l) => l.recursive !== false && /\/(Old cohort study|Projetos\/Current)$|raw-data/i.test(l.path)),
    "old projects' own folders are never listed in full");
  await page.locator(".line", { hasText: "Old cohort study" }).click();
  await page.locator("details#papers").waitFor();
  check((await page.locator("details#papers .count").textContent()) === "0", "old project's own notes not mistaken for papers");
  check(await page.locator('a[href*="dropbox.com/home/Projetos/Current/Old%20cohort%20study"]').count() === 1, "link to open the folder in Dropbox");

  // 9c. Staying signed in
  const expireToken = () => page.evaluate(() => {
    const a = JSON.parse(localStorage.getItem("rt.auth")); a.expires_at = 0; localStorage.setItem("rt.auth", JSON.stringify(a));
  });
  await expireToken();
  await page.goto(APP + "#/");
  await page.reload();
  await page.locator(".capture").waitFor();
  check(await page.locator("#signin").count() === 0, "reopening the app renews the sign-in without asking");
  tokenMode = "busy";
  await expireToken();
  await page.reload();
  await page.locator(".capture").waitFor();
  check(await page.locator("#signin").count() === 0, "a temporary Dropbox failure does not sign you out");
  check(await page.evaluate(() => !!JSON.parse(localStorage.getItem("rt.auth")).refresh_token), "sign-in kept on the phone");
  tokenMode = "revoked";
  await expireToken();
  await page.reload();
  await page.locator("#signin, #getcode").first().waitFor();
  check(true, "disconnecting the app in Dropbox returns to the sign-in screen");
  tokenMode = "ok";

  // 9d. Home-screen app: sign in with a code, and it sticks
  await page.addInitScript(() => Object.defineProperty(navigator, "standalone", { value: true }));
  await page.reload();
  await page.locator("#getcode").waitFor();
  check(await page.locator("text=Sign in once with a code").count() === 1, "home-screen app leads with code sign-in");
  await page.locator('#getcode[href^="https://www.dropbox.com"]').waitFor({ state: "attached" });
  check(await page.locator("#getcode").evaluate((a) => a.tagName === "A" && a.target === "_blank"),
    "'Get a code' is a ready-made link (opens on iPhone)");
  const [popup] = await Promise.all([ctx.waitForEvent("page"), page.click("#getcode")]);
  const authUrl = new URL(popup.url());
  check(authUrl.hostname === "www.dropbox.com" && !authUrl.searchParams.has("redirect_uri"), "code sign-in asks Dropbox to show a code");
  await popup.close();
  await page.evaluate(() => localStorage.removeItem("rt.pkce")); // phone lost local storage while away
  await page.reload(); // iPhone may reload the app while you're in Dropbox
  await page.locator("#code").waitFor();
  await page.fill("#code", "WRONGCODE");
  await page.click("#usecode");
  await page.locator("#signin-error", { hasText: "Sign-in didn't work" }).waitFor();
  check(await page.locator("#signin-error", { hasText: "home-screen app" }).count() === 1, "sign-in errors stay on screen with details");
  await page.fill("#code", "TESTCODE");
  await page.click("#usecode");
  await page.locator(".capture").waitFor();
  await page.reload();
  await page.locator(".capture").waitFor();
  check(await page.locator("#getcode").count() === 0, "still signed in after reopening the home-screen app");

  // 10. Layout: no sideways scrolling on a phone
  for (const h of ["#/", "#/p/statin-use-and-dementia-risk", "#/inbox", "#/settings"]) {
    await page.goto(APP + h);
    await page.waitForTimeout(300);
    const w = await page.evaluate(() => document.documentElement.scrollWidth);
    check(w <= 390, `no horizontal scroll on ${h} (${w}px)`);
  }
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(APP + "#/");
  await page.locator(".capture").waitFor();
  await shot("m-home-dark");

  check(errors.length === 0, "no JavaScript errors" + (errors.length ? ": " + errors.join(" | ") : ""));
  await browser.close();
})().catch(async (e) => { console.error(e); console.error("page errors:", JSON.stringify(globalThis.__errors || [])); process.exit(1); });
