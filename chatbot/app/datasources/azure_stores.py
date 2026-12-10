"""Azure implementations of DocumentStore and GraphStore.

CosmosDocumentStore is a thin adapter over the team's retrieval code in
writers/cosmos_search.py (B's P5 part), which already matches the live store:
database `scrisk`, hybrid search on `searchText`, query embeddings from the
same ONNX all-MiniLM-L6-v2 file in the lake that made the stored vectors.
`writers/`, `loader/` and `shared/` live at the repo root, next to `chatbot/`;
app/datasources/factory.py puts the repo root on sys.path when they are there.

The Azure SQL RelationalStore is SqlRelationalStore.azure_sql() in sql_relational.py.
Optional dependencies: see requirements-azure.txt.
"""
from __future__ import annotations

from app.datasources.base import DependencyPath, PathStep, SearchHit
from app.datasources.cache import BoundedCache, load_many


def lift_osv(doc: dict | None) -> dict | None:
    """Stored advisory documents keep `aliases`, `details` (and the affected package names)
    inside the OSV record; engine._facts reads them at the top level. Copy them up when missing."""
    if not doc:
        return doc
    osv = doc.get("osv") or {}
    if not doc.get("aliases"):
        doc["aliases"] = list(osv.get("aliases") or [])
    if not doc.get("details"):
        doc["details"] = osv.get("details") or doc.get("summary") or ""
    if not doc.get("packages"):
        doc["packages"] = sorted({(a.get("package") or {}).get("name") for a in osv.get("affected") or []}
                                 - {None})
    return doc


class CosmosDocumentStore:
    """Cosmos DB for NoSQL (database `scrisk`, containers `advisories` and `packages`), read with
    the read-only key through writers.cosmos_search.CosmosSearch."""

    embedding = "onnx:all-MiniLM-L6-v2 (lake)"
    ADVISORY_CACHE_SIZE = 5000
    PREFETCH_WORKERS = 8

    def __init__(self, endpoint: str, key: str, store=None, *, search=None):
        # key: cosmos-nosql-readonly-key. store: where the model file is read from
        # (LakeRaw(LAKE_URL) in Azure, LocalRaw(<folder>) on a laptop). `search` is for tests.
        if search is None:
            from writers.cosmos_search import CosmosSearch
            from writers.cosmos_writer import connect
            from writers.embedding import Embedder

            search = CosmosSearch(lambda: connect(endpoint, key), lambda: Embedder.from_store(store))
        self._search = search
        # Advisory documents by OSV id (None = no document). Cleared on reload (main.reload_metadata).
        self._advisories = BoundedCache(self.ADVISORY_CACHE_SIZE)

    def search_advisories(self, text: str, top: int = 5, packages: list[str] | None = None) -> list[SearchHit]:
        hits = self._search.search_advisories(text, top, packages)
        return [SearchHit(h["osvId"], 1.0 / h["rank"], lift_osv(h)) for h in hits]

    def search_packages(self, text: str, top: int = 5) -> list[SearchHit]:
        hits = self._search.search_packages(text, top)
        return [SearchHit(h["packageKey"], 1.0 / h["rank"], h) for h in hits]

    def advisory(self, osv_id: str) -> dict | None:
        return self._advisories.get_or_load(osv_id, lambda: self._load_advisory(osv_id))

    def _load_advisory(self, osv_id: str) -> dict | None:
        return lift_osv(self._search.advisory(osv_id))

    def prefetch_advisories(self, osv_ids) -> None:
        """Read the advisories not cached yet in parallel, so a cold question does not wait for
        one Cosmos round trip after another (engine._facts calls this before its loop)."""
        load_many(self._advisories, osv_ids, self._load_advisory, self.PREFETCH_WORKERS)

    def clear_cache(self) -> None:
        self._advisories.clear()

    def cache_stats(self) -> dict:
        return {"advisories": self._advisories.stats()}

    def package(self, package_key: str) -> dict | None:
        return self._search.package(package_key)

    def advisories_for_alias(self, alias: str) -> list[str]:
        return _ids(self._search.advisories_for_alias(alias))

    def advisories_for_package(self, name: str) -> list[str]:
        return _ids(self._search.advisories_for_package(name))


def _ids(rows) -> list[str]:
    """OSV ids, whether CosmosSearch returns plain ids or advisory dicts."""
    return [r["osvId"] if isinstance(r, dict) else r for r in rows or []]


class GremlinGraphStore:
    """Cosmos DB for Gremlin (database scrisk, graph dependencies), as C's writer stores it
    (writers/graph_writer.py, transform/graph.py): vertex ids are make_id(natural key), the partition
    key `pk` of a packageVersion is its package name, and every edge is also stored reversed, so a
    walk upward follows DEPENDED_ON_BY_<S> (with the forward edge's `requirement`) and stops at a
    version that has ROOT_OF_<S> to the application vertex (property `name`).

    The walk is level by level, as writers/graph_paths.py does: shortest first, never revisiting a
    version, and only through versions in the application's own closure (review issue 5)."""

    MAX_DEPTH = 12
    PATH_CACHE_SIZE = 2000
    PREFETCH_WORKERS = 4
    _LEVEL = ("g.V().has('pk', within(pks)).hasId(within(ids)).hasLabel('packageVersion')"
              ".project('key', 'up', 'roots').by('versionKey')"
              ".by(outE(up).project('k', 'r').by(inV().values('versionKey'))"
              ".by(coalesce(values('requirement'), constant(''))).fold())"
              ".by(out(rootof).values('name').fold())")

    def __init__(self, endpoint: str, key: str, database: str, graph: str, relational=None):
        from gremlin_python.driver import client, serializer

        self._client = client.Client(
            endpoint, "g", username=f"/dbs/{database}/colls/{graph}", password=key,
            message_serializer=serializer.GraphSONSerializersV2d0())
        self._rel = relational
        # paths() results by all their arguments. Cleared on reload (main.reload_metadata).
        self._paths = BoundedCache(self.PATH_CACHE_SIZE)

    @staticmethod
    def _id(natural_key: str) -> str:
        import hashlib

        return hashlib.sha256(natural_key.encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _pk(version_key: str) -> str:
        return version_key.removeprefix("npm:").rsplit("@", 1)[0]

    def _level(self, keys, snapshot: str) -> list[dict]:
        bindings = {"pks": sorted({self._pk(k) for k in keys}), "ids": [self._id(k) for k in keys],
                    "up": f"DEPENDED_ON_BY_{snapshot}", "rootof": f"ROOT_OF_{snapshot}"}
        rows = self._client.submit(self._LEVEL, bindings).all().result()
        return sorted(rows, key=lambda r: r["key"])

    def parents(self, version_key: str, snapshot: str) -> list[tuple[str, str | None]]:
        return [(u["k"], u["r"] or None) for r in self._level([version_key], snapshot) for u in r["up"]]

    def paths(self, application: str, snapshot: str, version_key: str, limit: int = 3) -> list[DependencyPath]:
        key = (application, snapshot, version_key, limit)
        return self._paths.get_or_load(key, lambda: self._walk(*key))

    def prefetch_paths(self, requests) -> None:
        """requests: (application, snapshot, version_key, limit) tuples; walks the uncached ones in
        parallel (engine._impact calls this before its loop)."""
        load_many(self._paths, requests, lambda key: self._walk(*key), self.PREFETCH_WORKERS)

    def clear_cache(self) -> None:
        self._paths.clear()

    def cache_stats(self) -> dict:
        return {"paths": self._paths.stats()}

    def _walk(self, application: str, snapshot: str, version_key: str, limit: int) -> list[DependencyPath]:
        members = None
        if self._rel is not None:
            _, members = self._rel.closure(application, snapshot)
            if version_key not in members:
                return []
        # below[parent] = (the version under it on the path, the requirement parent declares for it)
        below: dict[str, tuple[str, str | None] | None] = {version_key: None}
        frontier = [version_key]
        for _ in range(self.MAX_DEPTH + 1):
            rows = self._level(frontier, snapshot)
            roots = [r["key"] for r in rows if application in r["roots"]]
            if roots:
                return [self._path(application, snapshot, root, below) for root in roots[:limit]]
            frontier = []
            for r in rows:
                for u in sorted(r["up"], key=lambda u: u["k"]):
                    parent = u["k"]
                    if parent in below or (members is not None and parent not in members):
                        continue
                    below[parent] = (r["key"], u["r"] or None)
                    frontier.append(parent)
            if not frontier:
                break
        return []

    @staticmethod
    def _path(application, snapshot, root, below) -> DependencyPath:
        steps = [PathStep(root)]
        key = root
        while below[key] is not None:
            child, requirement = below[key]
            steps.append(PathStep(child, requirement))
            key = child
        return DependencyPath(snapshot, application, steps)
