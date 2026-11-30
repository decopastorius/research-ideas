"""Keep this copy of Research Tracker up to date from GitHub (standard library + git only).

The first update turns a downloaded ZIP folder into a git checkout of the project; after that,
each update fetches only what changed. Updates come from the project's default branch.

To turn automatic updates off, create an empty file named `no-auto-update` in
~/.research-tracker (in Terminal: touch ~/.research-tracker/no-auto-update).
"""
import json
import os
import shutil
import subprocess
from datetime import datetime

REPO_URL = "https://github.com/decopastorius/research-ideas.git"
HOME = os.path.join(os.path.expanduser("~"), ".research-tracker")
OPT_OUT = os.path.join(HOME, "no-auto-update")
INFO = os.path.join(HOME, "update.json")


def _git(folder, *args, timeout=120):
    return subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, timeout=timeout)


def enabled():
    return shutil.which("git") is not None and not os.path.exists(OPT_OUT)


def remote_head(url=REPO_URL):
    """(default branch, commit) of the project on GitHub."""
    r = subprocess.run(["git", "ls-remote", "--symref", url, "HEAD"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "couldn't reach GitHub")
    branch = sha = None
    for line in r.stdout.splitlines():
        if line.startswith("ref: ") and line.endswith("\tHEAD"):
            branch = line[5:-5].replace("refs/heads/", "", 1)
        elif line.endswith("\tHEAD"):
            sha = line.split("\t")[0]
    if not sha:
        raise RuntimeError("GitHub didn't report the latest version")
    return branch, sha


def local_head(folder):
    if not os.path.exists(os.path.join(folder, ".git")):
        return None
    r = _git(folder, "rev-parse", "HEAD")
    return r.stdout.strip() if r.returncode == 0 else None


def update(folder, url=REPO_URL, force=False):
    """Bring `folder` up to date. Returns {"updated": bool, "version": short id, "error": message or None}.

    `force` (the Update button) updates even if automatic updates are turned off."""
    result = {"updated": False, "version": (local_head(folder) or "")[:7], "error": None}
    if shutil.which("git") is None:
        result["error"] = "git isn't installed (it comes with Apple's command line developer tools)"
        return result
    if not force and not enabled():
        return result
    try:
        branch, sha = remote_head(url)
        if local_head(folder) == sha:
            return result
        if not os.path.exists(os.path.join(folder, ".git")):  # a downloaded ZIP: make it a checkout
            _git(folder, "init", "-q")
            _git(folder, "remote", "add", "origin", url)
        else:
            _git(folder, "remote", "set-url", "origin", url)
        fetch = _git(folder, "fetch", "-q", "--depth", "50", "origin", branch or "HEAD", timeout=300)
        if fetch.returncode != 0:
            raise RuntimeError(fetch.stderr.strip() or "download failed")
        reset = _git(folder, "reset", "-q", "--hard", "FETCH_HEAD")
        if reset.returncode != 0:
            raise RuntimeError(reset.stderr.strip() or "couldn't apply the update")
        result.update(updated=True, version=sha[:7])
        os.makedirs(HOME, exist_ok=True)
        with open(INFO, "w", encoding="utf-8") as f:
            json.dump({"version": sha[:7], "branch": branch, "updated": datetime.now().isoformat(timespec="minutes")}, f)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        result["error"] = str(e)
    return result


def version_info(folder):
    """What's installed, for the Settings page: {"version", "updated"}."""
    info = {"version": (local_head(folder) or "")[:7] or "downloaded copy", "updated": ""}
    try:
        with open(INFO, encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("version") == info["version"]:
            info["updated"] = saved.get("updated", "")
    except (OSError, ValueError):
        pass
    info["auto"] = enabled()
    return info
