"""Load values in background threads, newest request first."""
import threading
import time
from collections import OrderedDict, deque

from gi.repository import GLib

IN_USE = 3      # seconds since the last get()


class LazyLoader:
    """`get()` returns immediately; `on_ready` is called when a missing value has arrived.

    `load(key)` runs in a worker thread, `convert(value)` in the main thread. If loading
    fails, the value is `failed`. The oldest values are dropped as soon as the sum of all
    `cost(value)` exceeds `limit`. `get()` and `cancel()` belong to the main thread.
    """

    def __init__(self, load, on_ready, workers, limit, failed=None, convert=None,
                 cost=lambda value: 1):
        self._load = load
        self._on_ready = on_ready
        self._limit = limit
        self._failed = failed
        self._convert = convert
        self._cost = cost
        self._cache = OrderedDict()     # key: [value, cost, time of the last use], oldest use first
        self._total = 0
        self._failures = set()
        self._requested = set()
        self._queue = deque()
        self._condition = threading.Condition()
        for _ in range(workers):
            threading.Thread(target=self._work, daemon=True).start()

    def get(self, key, loading=None):
        """Return the value, or `loading` while it is not known yet."""
        if key in self._cache:
            self._cache.move_to_end(key)
            entry = self._cache[key]
            entry[2] = time.monotonic()
            return entry[0]
        if key not in self._requested:
            self._requested.add(key)
            with self._condition:
                self._queue.append(key)
                self._condition.notify()
        return loading

    def cancel(self):
        """Forget all waiting requests, e.g. because another folder is shown.

        Failures are forgotten as well: a network drive may be available again.
        """
        for key in self._failures:
            self._drop(key)
        self._failures.clear()
        with self._condition:
            for key in self._queue:
                self._requested.discard(key)
            self._queue.clear()

    def _drop(self, key):
        entry = self._cache.pop(key, None)
        if entry:
            self._total -= entry[1]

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
        if failed:
            self._failures.add(key)
        elif self._convert:
            value = self._convert(value)
        now = time.monotonic()
        self._cache[key] = [value, 1 if failed else self._cost(value), now]
        self._total += self._cache[key][1]
        while self._total > self._limit:
            oldest = next(iter(self._cache))
            if now - self._cache[oldest][2] < IN_USE:
                break  # still visible: it would be requested again immediately, in an endless loop
            self._drop(oldest)
        self._on_ready()
        return GLib.SOURCE_REMOVE
