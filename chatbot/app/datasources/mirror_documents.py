"""DocumentStore over the Cosmos documents copied into the local file (DOCUMENT_BACKEND=mirror).

The daily job (tableau/api_refresh/scripts/tableau/sync_azure_docs_graph.py) copies every document of
the Cosmos `advisories` and `packages` containers, with its stored vector, into the tables
DocAdvisory / DocPackage of tableau/extracts/scri_azure.db, the same file the chatbot already reads
for Azure SQL (SQL_MIRROR_PATH). This store answers what CosmosDocumentStore answers, without a
network call per question:

- point reads and lookups (advisory, package, alias, package name) from memory;
- search_advisories: the same hybrid as writers/cosmos_search.py, vector distance on the stored
  embedding plus BM25 on searchText, merged by reciprocal rank fusion (k = 60). The question is
  embedded with the same ONNX all-MiniLM-L6-v2 file (MODEL_ROOT or LAKE_URL); without it the
  search is full text only. Cosmos's own BM25 tokenizer differs slightly, so the order of
  near-ties can differ from Cosmos;
- search_packages: vector distance only, as in Cosmos.

clear_cache() re-reads the tables: main.reload_metadata() calls it when the daily job replaced the file.
"""
from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable

import numpy as np

from app.datasources.azure_stores import lift_osv
from app.datasources.base import SearchHit

log = logging.getLogger(__name__)

_TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_MAX_TERMS = 10      # as writers/cosmos_search.py
RRF_K = 60


def terms(text: str) -> list[str]:
    """The question's words, as writers/cosmos_search.terms picks them for FullTextScore."""
    out = []
    for t in _TERM.findall(text or ""):
        if len(t) > 1 and t.lower() not in out:
            out.append(t.lower())
    return out[:_MAX_TERMS]


class _Bm25:
    def __init__(self, texts: list[str], k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(t.lower() for t in _TERM.findall(x or "")) for x in texts]
        self.len = np.array([sum(c.values()) for c in self.tf], dtype=np.float32)
        self.avg = float(self.len.mean()) if len(self.len) else 0.0
        df = Counter(w for c in self.tf for w in c)
        n = len(texts)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def scores(self, words: list[str]) -> np.ndarray:
        out = np.zeros(len(self.tf), dtype=np.float32)
        for w in words:
            idf = self.idf.get(w)
            if idf is None:
                continue
            for i, c in enumerate(self.tf):
                f = c.get(w)
                if f:
                    out[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return out


def _matrix(blobs: list[bytes | None]) -> np.ndarray:
    dims = next((len(b) // 4 for b in blobs if b), 0)
    m = np.zeros((len(blobs), dims), dtype=np.float32)
    for i, b in enumerate(blobs):
        if b:
            m[i] = np.frombuffer(b, dtype=np.float32)
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.clip(norms, 1e-12, None)


class MirrorDocumentStore:
    embedding = "onnx:all-MiniLM-L6-v2 (local copy of Cosmos)"

    def __init__(self, path: str, embedder: Callable[[], object] | None = None):
        """path: the SQLite file with DocAdvisory / DocPackage. embedder: returns a writers.embedding
        Embedder (called on first search); None or a failure means full-text search only."""
        self.path = path
        self._embedder_factory, self._embedder, self._embedder_failed = embedder, None, False
        self._lock = threading.Lock()
        self._load()

    # ------------------------------------------------------------ loading
    def _load(self) -> None:
        conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        try:
            adv = conn.execute("SELECT Json, Embedding, SearchText FROM DocAdvisory ORDER BY OsvId").fetchall()
            pkg = conn.execute("SELECT Json, Embedding FROM DocPackage ORDER BY PackageKey").fetchall()
        except sqlite3.OperationalError as e:
            raise RuntimeError(f"{self.path} has no Cosmos copy (DocAdvisory/DocPackage): run the daily job "
                               f"with SYNC_DOCS_GRAPH=1, or use DOCUMENT_BACKEND=cosmos ({e})") from e
        finally:
            conn.close()
        advisories = [lift_osv(json.loads(j)) for j, _, _ in adv]
        packages = [json.loads(j) for j, _ in pkg]
        state = {
            "advisories": advisories, "packages": packages,
            "adv_by_id": {d["osvId"]: d for d in advisories},
            "pkg_by_key": {d["packageKey"]: d for d in packages},
            "adv_vec": _matrix([e for _, e, _ in adv]), "pkg_vec": _matrix([e for _, e in pkg]),
            "bm25": _Bm25([t or "" for _, _, t in adv]),
            "withdrawn": np.array([bool(d.get("withdrawn")) for d in advisories]),
        }
        alias, by_pkg = {}, {}
        for d in advisories:
            for a in [d["osvId"], *((d.get("osv") or {}).get("aliases") or [])]:
                alias.setdefault(a, []).append(d["osvId"])
            for n in d.get("packages") or []:
                by_pkg.setdefault(n, []).append(d["osvId"])
        state["alias"], state["by_pkg"] = alias, by_pkg
        with self._lock:
            self._s = state

    def clear_cache(self) -> None:
        """Re-read the tables (the daily job replaced the file)."""
        self._load()

    def cache_stats(self) -> dict:
        s = self._s
        return {"mirrorDocuments": {"advisories": len(s["advisories"]), "packages": len(s["packages"])}}

    # ------------------------------------------------------------ point reads
    def advisory(self, osv_id: str) -> dict | None:
        return self._s["adv_by_id"].get(osv_id)

    def package(self, package_key: str) -> dict | None:
        key = package_key if package_key.startswith("npm:") else f"npm:{package_key}"
        return self._s["pkg_by_key"].get(key)

    def advisories_for_alias(self, alias: str) -> list[str]:
        return list(self._s["alias"].get(alias, []))

    def advisories_for_package(self, name: str) -> list[str]:
        return list(self._s["by_pkg"].get(name, []))

    # ------------------------------------------------------------ search
    def _vector(self, text: str) -> np.ndarray | None:
        if self._embedder is None and not self._embedder_failed and self._embedder_factory:
            try:
                self._embedder = self._embedder_factory()
            except Exception:
                self._embedder_failed = True
                log.warning("embedding model unavailable; searching full text only", exc_info=True)
        if self._embedder is None:
            return None
        v = np.asarray(self._embedder.embed([text])[0], dtype=np.float32)
        return v / max(float(np.linalg.norm(v)), 1e-12)

    def search_advisories(self, text: str, top: int = 5, packages: list[str] | None = None) -> list[SearchHit]:
        s = self._s
        allowed = ~s["withdrawn"]
        if packages:
            wanted = set(packages)
            allowed &= np.array([bool(wanted.intersection(d.get("packages") or [])) for d in s["advisories"]])
        idx = np.flatnonzero(allowed)
        if not len(idx):
            return []
        fused = np.zeros(len(s["advisories"]), dtype=np.float64)
        vec = self._vector(text)
        if vec is not None:
            sim = s["adv_vec"][idx] @ vec
            for rank, i in enumerate(idx[np.argsort(-sim, kind="stable")], 1):
                fused[i] += 1.0 / (RRF_K + rank)
        words = terms(text)
        if words:
            bm = s["bm25"].scores(words)[idx]
            order = np.argsort(-bm, kind="stable")
            for rank, j in enumerate(order, 1):
                if bm[j] <= 0:
                    break
                fused[idx[j]] += 1.0 / (RRF_K + rank)
        ranked = sorted(idx, key=lambda i: -fused[i])[:top]
        return [SearchHit(s["advisories"][i]["osvId"], 1.0 / r, s["advisories"][i])
                for r, i in enumerate(ranked, 1) if fused[i] > 0]

    def search_packages(self, text: str, top: int = 5) -> list[SearchHit]:
        s = self._s
        vec = self._vector(text)
        if vec is None or not len(s["packages"]):
            return []
        order = np.argsort(-(s["pkg_vec"] @ vec), kind="stable")[:top]
        return [SearchHit(s["packages"][i]["packageKey"], 1.0 / r, s["packages"][i]) for r, i in enumerate(order, 1)]
