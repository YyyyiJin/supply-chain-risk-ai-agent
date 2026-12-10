"""Azure adapters without Azure: CosmosDocumentStore over a fake CosmosSearch, and the metadata reload."""
from app.datasources.azure_stores import CosmosDocumentStore


class FakeSearch:
    """Shapes as writers/cosmos_search.py returns them: dicts in rank order, `rank` 1 = best;
    advisory() returns the stored document (aliases/details still inside `osv`)."""

    STORED = {"id": "x", "osvId": "GHSA-1", "summary": "s", "searchText": "t",
              "osv": {"aliases": ["CVE-1"], "details": "long text",
                      "affected": [{"package": {"ecosystem": "npm", "name": "esbuild"}}]}}

    def search_advisories(self, text, top, packages):
        return [dict(self.STORED, rank=1), {"osvId": "GHSA-2", "rank": 2, "aliases": ["CVE-2"],
                                             "details": "d", "packages": ["vite"]}]

    def search_packages(self, text, top):
        return [{"packageKey": "npm:dayjs", "name": "dayjs", "rank": 1, "isUnmaintained": False}]

    def advisory(self, osv_id):
        return dict(self.STORED, osv=dict(self.STORED["osv"])) if osv_id == "GHSA-1" else None

    def package(self, key):
        return {"packageKey": key, "isUnmaintained": True}

    def advisories_for_alias(self, alias):
        return ["GHSA-1"] if alias == "CVE-1" else []

    def advisories_for_package(self, name):
        return [{"osvId": "GHSA-1"}]


def test_cosmos_adapter():
    store = CosmosDocumentStore("e", "k", search=FakeSearch())
    hits = store.search_advisories("q", 5)
    assert [(h.key, h.score) for h in hits] == [("GHSA-1", 1.0), ("GHSA-2", 0.5)]
    doc = store.advisory("GHSA-1")
    assert doc["aliases"] == ["CVE-1"] and doc["details"] == "long text" and doc["packages"] == ["esbuild"]
    assert store.advisory("nope") is None
    assert store.search_packages("q")[0].key == "npm:dayjs"
    assert store.advisories_for_alias("CVE-1") == ["GHSA-1"]
    assert store.advisories_for_package("esbuild") == ["GHSA-1"]


def test_metadata_reload_picks_up_new_snapshot(engine):
    from app.datasources.base import SnapshotInfo

    rel = engine.rel
    original = rel.live_snapshots
    try:
        extra = SnapshotInfo("W2099_01", "WEEKLY", "2099-01-05", True)
        rel.live_snapshots = lambda: [*original(), extra]
        engine.reload_metadata()
        assert "W2099_01" in engine.snapshot_by_label and engine.default_snapshot == "W2099_01"
        # A failed read keeps the previous values.
        rel.live_snapshots = lambda: (_ for _ in ()).throw(RuntimeError("down"))
        try:
            engine.reload_metadata()
        except RuntimeError:
            pass
        assert "W2099_01" in engine.snapshot_by_label
    finally:
        rel.live_snapshots = original
        engine.reload_metadata()


def test_gremlin_paths_match_local_graph(engine):
    """GremlinGraphStore over a fake Gremlin client that answers its level query from the SQLite edges,
    stored the way C's writer stores them (ids = make_id(key), reverse DEPENDED_ON_BY_/ROOT_OF_ edges)."""
    from collections import defaultdict

    from app.datasources.azure_stores import GremlinGraphStore
    from app.datasources.cache import BoundedCache

    rel, snap = engine.rel, "BASE"
    up = defaultdict(list)                      # child key -> [(parent key, requirement)]
    for parent, child, req, _ in rel.edges(snap):
        up[child].append((parent, req))
    roots = {}
    for app in engine.apps:
        root, _ = rel.closure(app, snap)
        if root:
            roots.setdefault(root, []).append(app)
    by_id = {GremlinGraphStore._id(k): k for k in set(up) | {p for v in up.values() for p, _ in v} | set(roots)}

    class Result:
        def __init__(self, rows): self.rows = rows
        def all(self): return self
        def result(self): return self.rows

    class FakeClient:
        def submit(self, query, b):
            assert b["up"] == f"DEPENDED_ON_BY_{snap}" and b["rootof"] == f"ROOT_OF_{snap}"
            keys = [by_id[i] for i in b["ids"] if i in by_id]
            assert all(GremlinGraphStore._pk(k) in b["pks"] for k in keys)
            return Result([{"key": k, "up": [{"k": p, "r": r or ""} for p, r in up.get(k, [])],
                            "roots": roots.get(k, [])} for k in keys])

    g = GremlinGraphStore.__new__(GremlinGraphStore)
    g._client, g._rel = FakeClient(), rel
    g._paths = BoundedCache(GremlinGraphStore.PATH_CACHE_SIZE)
    local = engine.graph.paths("vite", snap, "npm:esbuild@0.21.5", limit=1)[0]
    remote = g.paths("vite", snap, "npm:esbuild@0.21.5", limit=1)[0]
    assert remote.text() == local.text() == "vite@5.4.9 → esbuild@0.21.5"
    assert remote.steps[-1].requirement == local.steps[-1].requirement
    assert ("npm:vite@5.4.9", local.steps[-1].requirement) in g.parents("npm:esbuild@0.21.5", snap)
