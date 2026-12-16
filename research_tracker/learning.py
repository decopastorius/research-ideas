"""What Research Tracker has learned from your corrections (filled in by step 4; empty for now)."""
import json
import os

FILE = "_Research Tracker learning.json"  # in the first project folder: shared by your devices


def load(store):
    try:
        with open(os.path.join(store.roots[0], FILE), encoding="utf-8") as f:
            return json.load(f).get("votes", {})
    except (OSError, ValueError, IndexError, AttributeError):
        return {}


def learn(store, proj, entry, chosen):
    """Placeholder until step 4: learning from a correction or confirmation."""
    return None
