"""Load values in background threads, newest request first."""
import threading
from collections import OrderedDict, deque

from gi.repository import GLib


class LazyLoader:
    """`get()` returns immediately; `on_ready` is called when a missing value has arrived.

    `load(key)` runs in a worker thread, `convert(value)` in the main thread. If loading
    fails, the value is `failed`. `get()` and `cancel()` belong to the main thread.
    """

    def __init__(self, load, on_ready, workers, limit, failed=None, convert=None):
        self._load = load
        self._on_ready = on_ready
        self._limit = limit
        self._failed = failed
        self._convert = convert
        self._cache = OrderedDict()
        self._requested = set()
        self._queue = deque()
        self._condition = threading.Condition()
        for _ in range(workers):
            threading.Thread(target=self._work, daemon=True).start()

    def get(self, key, loading=None):
        """Return the value, or `loading` while it is not known yet."""
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        if key not in self._requested:
            self._requested.add(key)
            with self._condition:
                self._queue.append(key)
                self._condition.notify()
        return loading

    def cancel(self):
        """Forget all waiting requests, e.g. because another folder is shown."""
        with self._condition:
            for key in self._queue:
                self._requested.discard(key)
            self._queue.clear()

    def _work(self):
        while True:
            with self._condition:
                while not self._queue:
                    self._condition.wait()
                key = self._queue.pop()  # newest first: that is what the user is looking at
            try:
                value, failed = self._load(key), False
            except Exception:  # a broken image must not stop the worker
                value, failed = self._failed, True
            GLib.idle_add(self._deliver, key, value, failed)

    def _deliver(self, key, value, failed):
        self._requested.discard(key)
        self._cache[key] = self._convert(value) if self._convert and not failed else value
        while len(self._cache) > self._limit:
            self._cache.popitem(last=False)
        self._on_ready()
        return GLib.SOURCE_REMOVE
