// Minimal Dropbox client for a browser-only app: OAuth 2 with PKCE (no secret, no server)
// and the handful of file endpoints the app needs.

const AUTH_URL = "https://www.dropbox.com/oauth2/authorize";
const TOKEN_URL = "https://api.dropboxapi.com/oauth2/token";
const API = "https://api.dropboxapi.com/2";
const CONTENT = "https://content.dropboxapi.com/2";
const LS_AUTH = "rt.auth";
const LS_PKCE = "rt.pkce";

export class OfflineError extends Error {}
export class AuthError extends Error {
  constructor(message, code = "") { super(message); this.code = code; }
}
export class ApiError extends Error {
  constructor(status, summary, body) {
    super(summary || `Dropbox error ${status}`);
    this.status = status;
    this.summary = summary || "";
    this.body = body;
  }
}

const b64url = (bytes) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

async function pkcePair() {
  const verifier = b64url(crypto.getRandomValues(new Uint8Array(48)));
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  return { verifier, challenge: b64url(digest) };
}

// HTTP headers must be ASCII: escape everything else as JSON \u sequences.
const headerJson = (obj) => JSON.stringify(obj).replace(/[\u007f-￿]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));

function load(key) {
  try { return JSON.parse(localStorage.getItem(key) || "null"); } catch { return null; }
}
function save(key, value) {
  try { value === null ? localStorage.removeItem(key) : localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage blocked */ }
}

// The pending sign-in is also kept in a cookie (30 minutes), which survives cases where a phone
// pauses or restarts the app before its local storage has been written to disk.
const COOKIE = "rt_pkce";
const cookiePath = () => location.pathname.replace(/[^/]*$/, "");
function savePending(value) {
  save(LS_PKCE, value);
  try {
    document.cookie = value === null
      ? `${COOKIE}=; Max-Age=0; Path=${cookiePath()}; Secure; SameSite=Lax`
      : `${COOKIE}=${encodeURIComponent(JSON.stringify(value))}; Max-Age=1800; Path=${cookiePath()}; Secure; SameSite=Lax`;
  } catch { /* cookies blocked */ }
}
function loadPending() {
  const fromStorage = load(LS_PKCE);
  if (fromStorage) return fromStorage;
  try {
    const m = document.cookie.split("; ").find((c) => c.startsWith(COOKIE + "="));
    return m ? JSON.parse(decodeURIComponent(m.slice(COOKIE.length + 1))) : null;
  } catch { return null; }
}

export class Dropbox {
  constructor(appKey, redirectUri) {
    this.appKey = appKey;
    this.redirectUri = redirectUri;
    this.auth = load(LS_AUTH);
    // A sign-in belongs to one Dropbox app; if the app key changed, start fresh.
    // (Sign-ins saved before this check existed have no app_key and are also discarded.)
    if (this.auth && this.auth.app_key !== appKey) { this.auth = null; save(LS_AUTH, null); }
  }

  get signedIn() { return !!(this.auth && this.auth.refresh_token); }

  // ---- sign-in

  // Prepare both sign-in links up front. iPhone only opens a new window as the direct result of a
  // tap, so the links must be ready before the tap (no waiting inside the click handler).
  // One pending sign-in is reused for 15 minutes, so the app reloading while you're in Dropbox
  // doesn't invalidate the code you bring back.
  async prepareSignIn() {
    let pkce = loadPending();
    if (!pkce || !pkce.challenge || pkce.app_key !== this.appKey || Date.now() - (pkce.created || 0) > 15 * 60_000) {
      const { verifier, challenge } = await pkcePair();
      pkce = { verifier, challenge, state: b64url(crypto.getRandomValues(new Uint8Array(12))),
               redirect: this.redirectUri, app_key: this.appKey, created: Date.now() };
      savePending(pkce);
    }
    const base = {
      client_id: this.appKey, response_type: "code", code_challenge: pkce.challenge,
      code_challenge_method: "S256", token_access_type: "offline",
    };
    return {
      redirectUrl: `${AUTH_URL}?${new URLSearchParams({ ...base, redirect_uri: pkce.redirect, state: pkce.state })}`,
      codeUrl: `${AUTH_URL}?${new URLSearchParams(base)}`,
    };
  }

  // Finish sign-in with the code Dropbox sent back (redirect) or showed on screen (pasted).
  async finishSignIn(code, state = null) {
    const pkce = loadPending();
    if (!pkce) {
      throw new AuthError("This copy of the app didn't start that sign-in. Paste the code into the same place you tapped " +
        "“Get a code” (the home-screen app or the Chrome tab, not the other one), or tap “Get a code” again here.");
    }
    if (state !== null && state !== pkce.state) throw new AuthError("Sign-in didn't match. Please start again.");
    const body = new URLSearchParams({
      grant_type: "authorization_code", code: code.trim(), client_id: this.appKey, code_verifier: pkce.verifier,
    });
    if (state !== null && pkce.redirect) body.set("redirect_uri", pkce.redirect);
    const r = await this._tokenRequest(body);
    savePending(null);
    this._storeToken(r, r.refresh_token);
  }

  signOut() {
    const token = this.auth && this.auth.access_token;
    this.auth = null;
    save(LS_AUTH, null);
    if (token) fetch(`${API}/auth/token/revoke`, { method: "POST", headers: { Authorization: `Bearer ${token}` } }).catch(() => {});
  }

  async _tokenRequest(body) {
    let res;
    try {
      res = await fetch(TOKEN_URL, { method: "POST", body });
    } catch {
      throw new OfflineError("No connection");
    }
    const data = await res.json().catch(() => ({}));
    if (res.status === 429 || res.status >= 500) throw new OfflineError(`Dropbox is busy (${res.status})`);
    if (!res.ok) throw new AuthError(data.error_description || "Dropbox sign-in failed.", data.error || "");
    return data;
  }

  _storeToken(r, refreshToken) {
    this.auth = {
      access_token: r.access_token,
      refresh_token: refreshToken || (this.auth && this.auth.refresh_token),
      expires_at: Date.now() + (r.expires_in || 14400) * 1000,
      account_id: r.account_id || (this.auth && this.auth.account_id),
      app_key: this.appKey,
    };
    save(LS_AUTH, this.auth);
  }

  async _token(force = false) {
    if (!this.signedIn) throw new AuthError("Not signed in");
    if (force || !this.auth.access_token || Date.now() > this.auth.expires_at - 60_000) {
      try {
        const r = await this._tokenRequest(new URLSearchParams({
          grant_type: "refresh_token", refresh_token: this.auth.refresh_token, client_id: this.appKey,
        }));
        this._storeToken(r);
      } catch (e) {
        // Only forget the sign-in if Dropbox says it's no longer valid (e.g. the app was
        // disconnected in Dropbox). Network trouble or a busy server must not sign you out.
        if (e instanceof AuthError && ["invalid_grant", "invalid_client", "unauthorized_client"].includes(e.code)) this.signOut();
        else if (e instanceof AuthError) throw new OfflineError(e.message);
        throw e;
      }
    }
    return this.auth.access_token;
  }

  // ---- requests

  async _call(url, { arg, json, data, raw = false } = {}, retried = false) {
    const headers = { Authorization: `Bearer ${await this._token()}` };
    let body;
    if (arg !== undefined) headers["Dropbox-API-Arg"] = headerJson(arg);
    if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
    if (data !== undefined) { headers["Content-Type"] = "application/octet-stream"; body = data; }
    let res;
    try {
      res = await fetch(url, { method: "POST", headers, body });
    } catch {
      throw new OfflineError("No connection");
    }
    if (res.status === 401 && !retried) {
      await this._token(true);
      return this._call(url, { arg, json, data, raw }, true);
    }
    if (res.status === 429 || res.status >= 500) {
      if (!retried) {
        const wait = Math.min(10, Number(res.headers.get("Retry-After")) || 1);
        await new Promise((r) => setTimeout(r, wait * 1000));
        return this._call(url, { arg, json, data, raw }, true);
      }
      throw new OfflineError(`Dropbox is busy (${res.status})`);
    }
    if (!res.ok) {
      const text = await res.text();
      let parsed = {};
      try { parsed = JSON.parse(text); } catch { /* plain-text error */ }
      throw new ApiError(res.status, parsed.error_summary || text.slice(0, 200), parsed);
    }
    return raw ? res : res.json();
  }

  account() { return this._call(`${API}/users/get_current_account`); }

  // All entries under `path` (recursive), following pagination.
  listAll(path) { return this.listEntries(path, true); }

  // Entries in `path`; with recursive=false only its direct contents.
  async listEntries(path, recursive = false) {
    let r = await this._call(`${API}/files/list_folder`, { json: { path, recursive, include_deleted: false } });
    const entries = [...r.entries];
    while (r.has_more) {
      r = await this._call(`${API}/files/list_folder/continue`, { json: { cursor: r.cursor } });
      entries.push(...r.entries);
    }
    return entries;
  }

  async download(path) {
    const res = await this._call(`${CONTENT}/files/download`, { arg: { path }, raw: true });
    return res.text();
  }

  // mode: "add" (fails if it exists) or {rev} to update only if unchanged since that revision.
  // clientModified: the file's own date (e.g. a template file's), instead of now.
  upload(path, text, mode = "add", clientModified = null) {
    const m = mode === "add" ? "add" : mode === "overwrite" ? "overwrite" : { ".tag": "update", update: mode.rev };
    const arg = { path, mode: m, autorename: false, mute: true };
    if (clientModified) arg.client_modified = clientModified;
    return this._call(`${CONTENT}/files/upload`, { arg, data: new TextEncoder().encode(text) });
  }

  createFolder(path) { return this._call(`${API}/files/create_folder_v2`, { json: { path, autorename: false } }); }

  copy(from, to) { return this._call(`${API}/files/copy_v2`, { json: { from_path: from, to_path: to, autorename: false } }); }

  // Sub-folders directly inside `path` ("" is the top of the Dropbox).
  async listFolders(path) {
    let r = await this._call(`${API}/files/list_folder`, { json: { path, recursive: false } });
    const entries = [...r.entries];
    while (r.has_more) {
      r = await this._call(`${API}/files/list_folder/continue`, { json: { cursor: r.cursor } });
      entries.push(...r.entries);
    }
    return entries.filter((e) => e[".tag"] === "folder").map((e) => ({ name: e.name, path: e.path_display }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  remove(path) { return this._call(`${API}/files/delete_v2`, { json: { path } }); }
}
