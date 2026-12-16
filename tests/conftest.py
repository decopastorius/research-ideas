import os
import time

import pytest


@pytest.fixture
def toronto():
    """Run a test in Toronto time, then put the process's time zone back."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "America/Toronto"
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never reach real servers (Dropbox, Google, GitHub): any attempt fails loudly."""
    import urllib.request

    def blocked(*a, **k):
        raise AssertionError(f"a test tried to reach the network: {a[0] if a else k}")
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
