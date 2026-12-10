"""Build the three stores from settings. This is the only place that decides
whether the chatbot reads offline files or Azure."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.datasources.local_documents import LocalDocumentStore
from app.datasources.local_graph import LocalGraphStore
from app.datasources.sql_relational import SqlRelationalStore


@dataclass
class Stores:
    relational: SqlRelationalStore
    documents: object   # DocumentStore
    graph: object       # GraphStore


def build_stores(s: Settings) -> Stores:
    if s.relational_backend == "azure_sql" and s.sql_mirror_offline:
        # Never connect to Azure SQL: answer from the local copy, or the seed (see sql_mirror.py).
        from app.datasources.sql_mirror import MirroredRelationalStore

        relational = MirroredRelationalStore(None, s.sql_mirror_path, s.sql_mirror_refresh_utc,
                                             seed=s.sql_mirror_seed, offline=True)
    elif s.relational_backend == "azure_sql":
        if not s.azure_sql_connection_string:
            raise RuntimeError("RELATIONAL_BACKEND=azure_sql needs AZURE_SQL_CONNECTION_STRING")
        azure = SqlRelationalStore.azure_sql(s.azure_sql_connection_string, s.azure_sql_driver)
        if s.sql_mirror:
            # Copy Azure SQL into a local SQLite file once a day and answer from that file, so
            # questions do not keep the serverless database awake (see sql_mirror.py).
            from app.datasources.sql_mirror import MirroredRelationalStore

            skip = {t.strip() for t in s.sql_mirror_skip_tables.split(",") if t.strip()}
            relational = MirroredRelationalStore(azure._connect, s.sql_mirror_path, s.sql_mirror_refresh_utc, skip,
                                                 seed=s.sql_mirror_seed)
        else:
            relational = azure
    else:
        relational = SqlRelationalStore.sqlite(s.sqlite_path)

    if s.document_backend == "cosmos":
        if not (s.cosmos_endpoint and s.cosmos_key):
            raise RuntimeError("DOCUMENT_BACKEND=cosmos needs COSMOS_ENDPOINT and COSMOS_KEY")
        _team_code_on_path()
        from app.datasources.azure_stores import CosmosDocumentStore

        documents = CosmosDocumentStore(s.cosmos_endpoint, s.cosmos_key, model_store(s))
    elif s.document_backend == "mirror":
        # The Cosmos documents the daily job copied into the same local file as Azure SQL
        # (DocAdvisory / DocPackage in SQL_MIRROR_PATH): no Cosmos call per question.
        from app.datasources.mirror_documents import MirrorDocumentStore

        documents = MirrorDocumentStore(s.sql_mirror_path, _embedder(s))
    else:
        documents = LocalDocumentStore(s.docs_dir, s.embedding_provider)

    if s.graph_backend == "gremlin":
        if not (s.gremlin_endpoint and s.gremlin_key):
            raise RuntimeError("GRAPH_BACKEND=gremlin needs GREMLIN_ENDPOINT and GREMLIN_KEY")
        from app.datasources.azure_stores import GremlinGraphStore

        graph = GremlinGraphStore(s.gremlin_endpoint, s.gremlin_key, s.gremlin_database, s.gremlin_graph,
                                  relational=relational)
    else:
        # The local graph reads DependencyEdge: the SQLite build has it, and the daily job copies the
        # Gremlin DEPENDS_ON edges into the local copy of Azure SQL under that name.
        graph = LocalGraphStore(relational)
    return Stores(relational, documents, graph)


def _embedder(s: Settings):
    """A function returning the ONNX all-MiniLM-L6-v2 Embedder that made the stored vectors, or None
    when no model location is set (the mirror store then searches full text only)."""
    if not (s.model_root or s.lake_url):
        return None

    def load():
        _team_code_on_path()
        from writers.embedding import Embedder

        return Embedder.from_store(model_store(s))

    return load


def model_store(s: Settings):
    """Where writers.embedding.Embedder reads raw/models/all-MiniLM-L6-v2/ from."""
    from loader.raw_store import LakeRaw, LocalRaw

    if s.model_root:
        return LocalRaw(s.model_root)
    if s.lake_url:
        return LakeRaw(s.lake_url)
    raise RuntimeError("DOCUMENT_BACKEND=cosmos needs MODEL_ROOT (local model folder) or LAKE_URL (the lake)")


def _team_code_on_path() -> None:
    """writers/, loader/ and shared/ sit at the repo root, one level above chatbot/ (or next to app/
    in the Docker image). Make them importable without PYTHONPATH."""
    here = Path(__file__).resolve().parents[2]          # chatbot/ (or /srv in Docker)
    for root in (here, here.parent):
        if (root / "writers" / "cosmos_search.py").exists():
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            return
