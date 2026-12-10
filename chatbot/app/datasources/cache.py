"""A small in-process cache for the Azure stores (Cosmos advisory documents, Gremlin paths).

Those lookups are network round trips (~0.2-0.5 s each) and their data only changes with the
daily load, so main.reload_metadata() clears the caches whenever the local copy of Azure SQL is
replaced or reloaded: answers then match the same day's data as Tableau.
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterable
from concurrent.futures import ThreadPoolExecutor

_MISSING = object()


class BoundedCache:
    """Thread-safe LRU cache. A stored None is a cached miss (e.g. an advisory with no document)."""

    def __init__(self, maxsize: int):
        self.maxsize = maxsize
        self._data: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    def lookup(self, key: Hashable):
        """The cached value, or _MISSING. Counts a hit or a miss."""
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                self.hits += 1
                return self._data[key]
            self.misses += 1
            return _MISSING

    def __contains__(self, key: Hashable) -> bool:
        with self._lock:
            return key in self._data

    def put(self, key: Hashable, value) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def get_or_load(self, key: Hashable, load: Callable[[], object]):
        value = self.lookup(key)
        if value is _MISSING:
            value = load()
            self.put(key, value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = self.misses = 0

    def stats(self) -> dict:
        with self._lock:
            return {"size": len(self._data), "maxsize": self.maxsize, "hits": self.hits, "misses": self.misses}


def load_many(cache: BoundedCache, keys: Iterable[Hashable], load: Callable[[Hashable], object],
              workers: int) -> None:
    """Fill the cache for the keys it does not hold yet, `workers` lookups at a time.
    A failed lookup is left out (the caller's own lookup then retries it and reports the error)."""
    todo = list(dict.fromkeys(k for k in keys if k not in cache))
    if not todo:
        return

    def one(key):
        try:
            cache.put(key, load(key))
        except Exception:
            pass

    if len(todo) == 1 or workers <= 1:
        for k in todo:
            one(k)
        return
    with ThreadPoolExecutor(max_workers=min(workers, len(todo))) as pool:
        list(pool.map(one, todo))
