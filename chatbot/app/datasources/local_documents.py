"""DocumentStore over data/docs/*.jsonl (local stand-in for Cosmos DB for NoSQL).

Hybrid search follows the design (section 5.4): a vector ranking and a full
text ranking merged with reciprocal rank fusion (RRF).

  * full text: BM25 over the whole advisory text (summary + details + aliases)
  * vector:    by default a TF-IDF vector (no model download needed). Set
               EMBEDDING_PROVIDER=minilm to use all-MiniLM-L6-v2 (384-d, the
               model the design uses) through sentence-transformers.
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from app.datasources.base import SearchHit

log = logging.getLogger(__name__)
_TOKEN = re.compile(r"[a-z0-9][a-z0-9_.\-]*[a-z0-9]|[a-z0-9]")
RRF_K = 60


def tokens(text: str) -> list[str]:
    return _TOKEN.findall((text or "").lower())


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(tokens(d)) for d in docs]
        self.len = np.array([sum(t.values()) for t in self.tf], dtype=float)
        self.avg = float(self.len.mean()) if len(docs) else 0.0
        df = Counter(term for t in self.tf for term in t)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> np.ndarray:
        q = tokens(query)
        out = np.zeros(len(self.tf))
        for i, tf in enumerate(self.tf):
            s = 0.0
            for term in q:
                f = tf.get(term)
                if f:
                    s += self.idf[term] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
            out[i] = s
        return out


class _Index:
    def __init__(self, docs: list[dict], full_text: list[str], vector_text: list[str], embedder):
        self.docs = docs
        self.bm25 = BM25(full_text)
        self.embedder = embedder
        if embedder is not None:
            self.vectors = embedder.encode(vector_text, normalize_embeddings=True, batch_size=64)
            self.tfidf = None
        else:
            self.tfidf = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True, stop_words="english")
            self.vectors = self.tfidf.fit_transform(vector_text)

    def _vector_scores(self, query: str) -> np.ndarray:
        if self.embedder is not None:
            q = self.embedder.encode([query], normalize_embeddings=True)[0]
            return self.vectors @ q
        q = self.tfidf.transform([query])
        return (self.vectors @ q.T).toarray().ravel()

    def search(self, query: str, top: int, allowed: np.ndarray | None = None) -> list[tuple[int, float]]:
        """Reciprocal rank fusion of the vector and full-text rankings."""
        fused: dict[int, float] = {}
        for scores in (self._vector_scores(query), self.bm25.scores(query)):
            order = np.argsort(-scores)
            rank = 0
            for idx in order:
                if scores[idx] <= 0:
                    break
                if allowed is not None and not allowed[idx]:
                    continue
                rank += 1
                fused[int(idx)] = fused.get(int(idx), 0.0) + 1.0 / (RRF_K + rank)
                if rank >= 50:
                    break
        return sorted(fused.items(), key=lambda kv: -kv[1])[:top]


class LocalDocumentStore:
    def __init__(self, docs_dir: str | Path, embedding_provider: str = "tfidf"):
        docs_dir = Path(docs_dir)
        self.advisories = [json.loads(l) for l in open(docs_dir / "advisories.jsonl", encoding="utf-8")]
        self.packages = [json.loads(l) for l in open(docs_dir / "packages.jsonl", encoding="utf-8")]
        self._adv_by_id = {d["osvId"]: d for d in self.advisories}
        self._pkg_by_key = {d["packageKey"]: d for d in self.packages}
        self._alias: dict[str, list[str]] = {}
        self._by_package: dict[str, list[str]] = {}
        for d in self.advisories:
            for name in d.get("packages", []):
                self._by_package.setdefault(name, []).append(d["osvId"])
        for d in self.advisories:
            for a in [d["osvId"], *d.get("aliases", [])]:
                self._alias.setdefault(a.upper(), []).append(d["osvId"])

        # Embedding model (the other model in the system). Local default: TF-IDF, no model.
        # MOVING TO AZURE: with DOCUMENT_BACKEND=cosmos the vectors live in Cosmos DB and
        # the query vector is computed in azure_stores.CosmosDocumentStore._embed(); this
        # class is then not used. Keep all-MiniLM-L6-v2 there, or switch both the loader
        # and _embed() to an Azure OpenAI embedding deployment (then the vector policy
        # dimension must match, e.g. 1536 for text-embedding-3-small).
        embedder = None
        if embedding_provider == "minilm":
            try:
                from sentence_transformers import SentenceTransformer

                embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
            except Exception as exc:  # fall back to TF-IDF when the model is unavailable
                log.warning("MiniLM unavailable (%s); using TF-IDF vectors", exc)
        self.embedding = "all-MiniLM-L6-v2" if embedder else "tfidf"

        adv_full = [" ".join([d["osvId"], " ".join(d.get("aliases", [])), d.get("summary") or "",
                              d.get("details") or "", " ".join(d.get("packages", [])), " ".join(d.get("cwe", []))])
                    for d in self.advisories]
        adv_vec = [f"{d.get('embeddingText') or ''} {' '.join(d.get('packages', []))}" for d in self.advisories]
        self._adv_index = _Index(self.advisories, adv_full, adv_vec, embedder)
        pkg_text = [d.get("embeddingText") or d["name"] for d in self.packages]
        self._pkg_index = _Index(self.packages, pkg_text, pkg_text, embedder)

    # ------------------------------------------------------------ point reads
    def advisory(self, osv_id: str) -> dict | None:
        return self._adv_by_id.get(osv_id)

    def package(self, package_key: str) -> dict | None:
        return self._pkg_by_key.get(package_key)

    def advisories_for_alias(self, alias: str) -> list[str]:
        return list(self._alias.get(alias.upper(), []))

    def advisories_for_package(self, name: str) -> list[str]:
        return list(self._by_package.get(name, []))

    # ------------------------------------------------------------ search
    def search_advisories(self, text: str, top: int = 5, packages: list[str] | None = None) -> list[SearchHit]:
        allowed = None
        if packages:
            wanted = set(packages)
            allowed = np.array([bool(wanted.intersection(d.get("packages", []))) for d in self.advisories])
        return [SearchHit(self.advisories[i]["osvId"], s, self.advisories[i])
                for i, s in self._adv_index.search(text, top, allowed)]

    def search_packages(self, text: str, top: int = 5) -> list[SearchHit]:
        return [SearchHit(self.packages[i]["packageKey"], s, self.packages[i])
                for i, s in self._pkg_index.search(text, top)]
