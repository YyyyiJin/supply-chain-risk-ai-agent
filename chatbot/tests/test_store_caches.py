"""Caches of the Azure stores (Cosmos advisories, Gremlin paths), with fakes: no Azure."""
import threading

from app.datasources.azure_stores import CosmosDocumentStore, GremlinGraphStore
from app.datasources.cache import BoundedCache, load_many


def test_bounded_cache_hit_miss_bound_and_clear():
    c = BoundedCache(2)
    calls = []
    load = lambda k: (calls.append(k), k.upper())[1]
    assert c.get_or_load("a", lambda: load("a")) == "A"
    assert c.get_or_load("a", lambda: load("a")) == "A"
    assert calls == ["a"] and c.stats() == {"size": 1, "maxsize": 2, "hits": 1, "misses": 1}
    c.put("b", None)                      # a cached miss
    assert c.get_or_load("b", lambda: load("b")) is None and calls == ["a"]
    c.get_or_load("a", lambda: load("a"))  # "a" is now the most recent, so "b" goes first
    c.put("c", "C")
    assert "a" in c and "c" in c and "b" not in c and c.stats()["size"] == 2
    c.clear()
    assert c.stats() == {"size": 0, "maxsize": 2, "hits": 0, "misses": 0}


def test_load_many_skips_cached_and_failed_keys():
    c = BoundedCache(10)
    c.put("x", 1)
    seen = []

    def load(k):
        seen.append(k)
        if k == "bad":
            raise RuntimeError("down")
        return k

    load_many(c, ["x", "y", "z", "y", "bad"], load, workers=4)
    assert sorted(seen) == ["bad", "y", "z"]
    assert "y" in c and "z" in c and "bad" not in c


class CountingSearch:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def advisory(self, osv_id):
        with self.lock:
            self.calls.append(osv_id)
        return {"osvId": osv_id, "osv": {"aliases": [f"CVE-{osv_id}"]}} if osv_id != "none" else None


def test_cosmos_advisory_cache_and_prefetch():
    search = CountingSearch()
    store = CosmosDocumentStore("e", "k", search=search)
    store.prefetch_advisories(["A", "B", "none", "A"])
    assert sorted(search.calls) == ["A", "B", "none"]
    assert store.advisory("A")["aliases"] == ["CVE-A"]
    assert store.advisory("none") is None          # the miss is cached too
    assert sorted(search.calls) == ["A", "B", "none"]
    assert store.cache_stats()["advisories"]["hits"] == 2
    store.clear_cache()
    store.advisory("A")
    assert search.calls.count("A") == 2


def _gremlin_with_fake_walk():
    g = GremlinGraphStore.__new__(GremlinGraphStore)
    g._paths = BoundedCache(3)
    g.walks = []
    g._walk = lambda app, snap, key, limit: (g.walks.append((app, snap, key, limit)), [f"{app}>{key}"])[1]
    return g


def test_gremlin_paths_cache_bound_and_prefetch():
    g = _gremlin_with_fake_walk()
    assert g.paths("vite", "W1", "npm:a@1", limit=2) == ["vite>npm:a@1"]
    g.paths("vite", "W1", "npm:a@1", limit=2)
    g.paths("vite", "W1", "npm:a@1", limit=1)      # another limit is another key
    assert len(g.walks) == 2
    g.prefetch_paths([("vite", "W1", "npm:a@1", 2), ("nuxt", "W1", "npm:b@1", 2), ("vue", "W1", "npm:c@1", 2)])
    assert len(g.walks) == 4                       # only the two new ones were walked
    assert g.cache_stats()["paths"]["size"] == 3   # bounded at 3
    g.clear_cache()
    assert g.cache_stats()["paths"]["size"] == 0


def test_reload_clears_store_caches():
    import app.main as m

    class E:
        docs = CosmosDocumentStore("e", "k", search=CountingSearch())
        graph = _gremlin_with_fake_walk()

    e = E()
    e.docs.advisory("A")
    e.graph.paths("vite", "W1", "npm:a@1")
    stats = m.store_cache_stats(e)
    assert stats["advisories"]["size"] == 1 and stats["paths"]["size"] == 1
    m.clear_store_caches(e)
    stats = m.store_cache_stats(e)
    assert stats["advisories"]["size"] == 0 and stats["paths"]["size"] == 0


def test_reload_metadata_clears_caches(monkeypatch):
    import app.main as m

    class E:
        rel = object()                 # no refresh(): nothing to reopen
        snapshots = []
        default_snapshot = None
        docs = CosmosDocumentStore("e", "k", search=CountingSearch())
        graph = _gremlin_with_fake_walk()

        def reload_metadata(self):
            pass

    e = E()
    e.docs.advisory("A")
    e.graph.paths("vite", "W1", "npm:a@1")
    monkeypatch.setattr(m, "engine", lambda: e)
    assert m.reload_metadata()["reloaded"] is True
    assert e.docs.cache_stats()["advisories"]["size"] == 0 and e.graph.cache_stats()["paths"]["size"] == 0
