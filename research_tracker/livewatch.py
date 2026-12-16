"""Record every save as it happens, instead of only what a check every 15 minutes finds.

macOS tells the app the moment a file changes in your project folders (FSEvents, through the
`watchdog` library). Each change is queued here and recorded by the activity watcher's own thread
(activity.Watcher.record_changes) at the file's real save time, so repeated saves of a figure at
21:02, 21:06 and 21:11 are three events, not one. The 15-minute check stays as a safety net and
never records a save twice.

Saves made while this computer was off or asleep, or on another computer, are filled in from
Dropbox's version history (fill_in, with the Mac app's Dropbox access) after a gap and once a day.
"""
import os
import queue
import threading

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
except ImportError:  # not installed yet: the 15-minute check still works
    Observer = None
    FileSystemEventHandler = object

changes = queue.Queue()  # absolute paths that changed, drained by the activity watcher


class _Handler(FileSystemEventHandler):
    def on_any_event(self, event):
        if getattr(event, "is_directory", False):
            return
        for path in (getattr(event, "dest_path", None), getattr(event, "src_path", None)):
            if path:
                changes.put(os.fsdecode(path))


class LiveWatch:
    """Keeps an observer on each project folder (and on code folders linked into projects)."""

    def __init__(self):
        self.observer = None
        self.watched = {}  # real path -> watch
        self.lock = threading.Lock()

    @property
    def available(self):
        return Observer is not None

    def update(self, folders):
        """Watch exactly these folders (real paths), starting the observer the first time."""
        if not self.available:
            return False
        with self.lock:
            if self.observer is None:
                self.observer = Observer()
                self.observer.daemon = True
                self.observer.start()
            wanted = {os.path.realpath(f) for f in folders if os.path.isdir(f)}
            # Folders inside another watched folder are covered by it (watches are recursive).
            wanted = {f for f in wanted if not any(f != o and f.startswith(o + os.sep) for o in wanted)}
            for path in list(self.watched):
                if path not in wanted:
                    try:
                        self.observer.unschedule(self.watched.pop(path))
                    except Exception:
                        self.watched.pop(path, None)
            for path in wanted - set(self.watched):
                try:
                    self.watched[path] = self.observer.schedule(_Handler(), path, recursive=True)
                except Exception:  # unreadable folder: the 15-minute check covers it
                    pass
        return True

    def stop(self):
        with self.lock:
            if self.observer:
                self.observer.stop()
                self.observer = None
                self.watched = {}


def drain():
    """All paths queued since the last call (each once)."""
    out = []
    while True:
        try:
            p = changes.get_nowait()
        except queue.Empty:
            return list(dict.fromkeys(out))
        out.append(p)
