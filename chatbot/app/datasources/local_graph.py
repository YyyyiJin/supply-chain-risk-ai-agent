"""GraphStore over the DependencyEdge table (local stand-in for Cosmos DB for Gremlin).

Edges are merged across closures within a snapshot, exactly as the design
merges DEPENDS_ON_<S> edges. Every path is therefore walked only through
versions that are in the application's own closure (ClosureMember), which is
the fix for review issue 5.
"""
from __future__ import annotations

import threading
from collections import defaultdict, deque

from app.datasources.base import DependencyPath, PathStep
from app.datasources.sql_relational import SqlRelationalStore


class LocalGraphStore:
    def __init__(self, relational: SqlRelationalStore):
        self._rel = relational
        self._lock = threading.Lock()
        self._children: dict[str, dict[str, list[tuple[str, str | None, str]]]] = {}
        self._parents: dict[str, dict[str, list[tuple[str, str | None]]]] = {}

    def _load(self, snapshot: str):
        with self._lock:
            if snapshot in self._children:
                return
            kids, parents = defaultdict(list), defaultdict(list)
            for parent, child, req, typ in self._rel.edges(snapshot):
                kids[parent].append((child, req, typ))
                parents[child].append((parent, req))
            self._children[snapshot], self._parents[snapshot] = kids, parents

    def clear_cache(self) -> None:
        """Forget the edges read so far (main.reload_metadata: the local file was replaced)."""
        with self._lock:
            self._children, self._parents = {}, {}

    def cache_stats(self) -> dict:
        return {"localGraphSnapshots": sorted(self._children)}

    def paths(self, application: str, snapshot: str, version_key: str, limit: int = 3) -> list[DependencyPath]:
        self._load(snapshot)
        root, members = self._rel.closure(application, snapshot)
        if root is None or version_key not in members:
            return []
        if root == version_key:
            return [DependencyPath(snapshot, application, [PathStep(root)])]
        kids = self._children[snapshot]
        # BFS keeping every shortest-path predecessor, then enumerate paths.
        depth, preds = {root: 0}, defaultdict(list)
        q = deque([root])
        while q:
            v = q.popleft()
            if version_key in depth and depth[v] >= depth[version_key]:
                break
            for child, req, typ in kids.get(v, ()):
                if child not in members:
                    continue
                if child not in depth:
                    depth[child] = depth[v] + 1
                    q.append(child)
                if depth[child] == depth[v] + 1:
                    preds[child].append((v, req, typ))
        if version_key not in depth:
            return []
        out: list[DependencyPath] = []

        def walk(node: str, suffix: list[PathStep]):
            if len(out) >= limit:
                return
            if node == root:
                out.append(DependencyPath(snapshot, application, [PathStep(root)] + suffix))
                return
            for parent, req, typ in preds[node]:
                walk(parent, [PathStep(node, req, typ)] + suffix)

        walk(version_key, [])
        return out

    def parents(self, version_key: str, snapshot: str) -> list[tuple[str, str | None]]:
        self._load(snapshot)
        return list(self._parents[snapshot].get(version_key, []))
