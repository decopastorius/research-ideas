"""Menu bar icon for the Mac: shows the running timer and gives quick actions.

Uses `rumps` (installed on macOS only). The display logic (`menu_state`) has no Mac dependencies
so it can be tested anywhere; `run()` needs macOS and must be called on the main thread.
"""
import webbrowser
from datetime import datetime

from . import timer as running

NON_SRED = "Non-SR&ED"


def _label(activity):
    return "Not SR&ED" if activity == NON_SRED else activity


def menu_state(state, now=None, title_chars=22):
    """(menu bar title, status line, timer running?) for a running-timer state (or None)."""
    if not state:
        return "⏱", "No timer running", False
    mins = running.elapsed_minutes(state, now or datetime.now())
    act = _label(state.get("activity") or "")
    short = act if len(act) <= title_chars else act[: title_chars - 1] + "…"
    title = f"⏱ {mins // 60}:{mins % 60:02d}" + (f" · {short}" if act else " · choose activity")
    status = f"{state.get('title', '')}: {state.get('note') or act or 'running'}"
    return title, status, True


def run(get_store, url):
    import rumps
    try:  # no Dock icon: live only in the menu bar
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    except Exception:
        pass

    class TrackerMenu(rumps.App):
        def __init__(self):
            super().__init__("Research Tracker", title="⏱", quit_button=None)
            self.status = rumps.MenuItem("No timer running")
            self.stop_item = rumps.MenuItem("Stop timer", callback=self.stop)
            self.menu = [
                self.status, None,
                rumps.MenuItem("Open timer…", callback=lambda _: webbrowser.open(url + "timer")),
                self.stop_item,
                rumps.MenuItem("Start a timer…", callback=lambda _: webbrowser.open(url + "timer")),
                None,
                rumps.MenuItem("Open Research Tracker", callback=lambda _: webbrowser.open(url)),
                rumps.MenuItem("Check for updates…", callback=lambda _: webbrowser.open(url + "settings#update")),
                None,
                rumps.MenuItem("Quit Research Tracker", callback=lambda _: rumps.quit_application()),
            ]
            self.ticker = rumps.Timer(self.refresh, 15)
            self.ticker.start()
            self.refresh(None)

        def _state(self):
            store = get_store()
            return store, (running.load(store) if store and store.roots else None)

        def refresh(self, _):
            _, state = self._state()
            title, status, on = menu_state(state)
            self.title = title
            self.status.title = status
            self.stop_item.set_callback(self.stop if on else None)  # greyed out when nothing runs

        def stop(self, _):
            store, state = self._state()
            if not state:
                return
            if not state.get("activity"):
                webbrowser.open(url + "timer?stop=1")  # choose the activity first
                return
            running.stop(store)
            self.refresh(None)

    TrackerMenu().run()
