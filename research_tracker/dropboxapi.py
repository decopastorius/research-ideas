"""The Mac app's own (read-only use of) Dropbox access, for reading file version history.

Sign-in is the same as the phone's: PKCE without a redirect, so Dropbox shows a code that you paste
into the app. The long-lived refresh token is kept in ~/.research-tracker/dropbox.json (only on this
computer, readable only by you). The app key is the phone app's (mobile/config.js).
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

TOKEN_FILE = os.path.join(os.path.expanduser("~"), ".research-tracker", "dropbox.json")
AUTH_URL = "https://www.dropbox.com/oauth2/authorize"
TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
API = "https://api.dropboxapi.com/2"
CONFIG_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mobile", "config.js")


class DropboxError(Exception):
    pass


def app_key():
    try:
        with open(CONFIG_JS, encoding="utf-8") as f:
            m = re.search(r'DROPBOX_APP_KEY\s*=\s*"([^"]+)"', f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def start_sign_in():
    """(URL to open, verifier to keep until the code comes back)."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urllib.parse.urlencode({"client_id": app_key(), "response_type": "code", "code_challenge": challenge,
                                    "code_challenge_method": "S256", "token_access_type": "offline"})
    return f"{AUTH_URL}?{query}", verifier


def _post_form(url, fields):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode())
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise DropboxError(f"Dropbox said: {detail}")
    except OSError as e:
        raise DropboxError(f"Couldn't reach Dropbox: {e}")


def finish_sign_in(code, verifier, path=None):
    tok = _post_form(TOKEN_URL, {"grant_type": "authorization_code", "code": code.strip(), "client_id": app_key(),
                                 "code_verifier": verifier})
    data = {"refresh_token": tok["refresh_token"], "access_token": tok.get("access_token", ""),
            "expires": time.time() + int(tok.get("expires_in", 0)) - 60, "account_id": tok.get("account_id", "")}
    _save(data, path)
    return data


def _save(data, path=None):
    path = path or TOKEN_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _load(path=None):
    try:
        with open(path or TOKEN_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def connected(path=None):
    return bool((_load(path) or {}).get("refresh_token"))


def disconnect(path=None):
    try:
        os.remove(path or TOKEN_FILE)
    except OSError:
        pass


class Client:
    """Just what reconstruction needs: list a folder (recursively) and list a file's revisions."""

    def __init__(self, path=None):
        self.path = path
        self.data = _load(path)
        if not self.data or not self.data.get("refresh_token"):
            raise DropboxError("The Mac app isn't connected to Dropbox yet.")

    def _token(self):
        if self.data.get("access_token") and self.data.get("expires", 0) > time.time():
            return self.data["access_token"]
        tok = _post_form(TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": self.data["refresh_token"],
                                     "client_id": app_key()})
        self.data.update(access_token=tok["access_token"], expires=time.time() + int(tok.get("expires_in", 0)) - 60)
        _save(self.data, self.path)
        return self.data["access_token"]

    def call(self, endpoint, body, tries=6):
        for attempt in range(tries):
            req = urllib.request.Request(f"{API}/{endpoint}", data=json.dumps(body).encode(),
                                         headers={"Authorization": f"Bearer {self._token()}",
                                                  "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:  # too many requests / busy: wait and try again
                    time.sleep(float(e.headers.get("Retry-After") or 2 ** attempt))
                    continue
                if e.code == 401:
                    self.data["access_token"] = ""
                    continue
                if e.code == 409:
                    return None  # not found (e.g. the file was moved meanwhile)
                raise DropboxError(f"Dropbox said: {e.read().decode('utf-8', 'replace')[:300]}")
            except OSError as e:
                if attempt == tries - 1:
                    raise DropboxError(f"Couldn't reach Dropbox: {e}")
                time.sleep(2 ** attempt)
        raise DropboxError("Dropbox kept asking to slow down; try again later.")

    def list_files(self, path):
        """Every file under `path`: [(path_display, server_modified datetime)]."""
        r = self.call("files/list_folder", {"path": path, "recursive": True, "include_deleted": False})
        if r is None:
            raise DropboxError(f"Dropbox has no folder {path}.")
        out = []
        while True:
            for e in r.get("entries", []):
                if e.get(".tag") == "file":
                    out.append((e["path_display"], _when(e.get("server_modified"))))
            if not r.get("has_more"):
                return out
            r = self.call("files/list_folder/continue", {"cursor": r["cursor"]})

    def revisions(self, path):
        """Save times (local) of a file's versions, newest first."""
        r = self.call("files/list_revisions", {"path": path, "mode": "path", "limit": 100})
        if not r:
            return []
        return [t for t in (_when(e.get("client_modified") or e.get("server_modified")) for e in r.get("entries", [])) if t]


def _when(text):
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def dropbox_path(local):
    """A local folder's path as Dropbox shows it (/Projetos/Current/...), if it's inside Dropbox; else ""."""
    from . import settings as settings_mod
    for box in settings_mod.find_dropbox():
        if local == box or local.startswith(box.rstrip(os.sep) + os.sep):
            return "/" + os.path.relpath(local, box).replace(os.sep, "/")
    return ""
