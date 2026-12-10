#!/usr/bin/env python3
"""Add the Cosmos DB documents and the Gremlin dependency edges to the local copy of Azure SQL.

Run by the daily job right after sync_azure_sql.py, on the same SQLite file, before it is published
as tableau/extracts/scri_azure.db. The local chatbot then answers from that one file
(DOCUMENT_BACKEND=mirror, GRAPH_BACKEND=local) and Cosmos / Gremlin are read once a day, not per question.

Tables added (nothing else in the file changes):
    DocAdvisory     one row per document of the Cosmos `advisories` container
    DocPackage      one row per document of the Cosmos `packages` container
                    (Json = the document without its vector and system fields, Embedding = its
                    384 float32 numbers, so the chatbot's vector search needs no Cosmos call)
    DependencyEdge  the DEPENDS_ON_<snapshot> edges of every live snapshot (Snapshot.IsLive = 1), with the
                    same columns as the local build (chatbot/data/schema.sql), which the chatbot's
                    LocalGraphStore reads. Edge ends are vertex ids = make_id(VersionKey), mapped
                    back through PackageVersion.
_mirror_meta gains docs_graph_downloaded_at and docs_graph_row_counts, and row_counts gets the three tables.

All or nothing: everything is written in one transaction. If any read fails, the file is left as
sync_azure_sql.py wrote it and the script exits 1, so the daily job fails and publishes nothing.

Connection: COSMOS_ENDPOINT, COSMOS_KEY (the read-only key is enough), GREMLIN_ENDPOINT, GREMLIN_KEY,
GREMLIN_DATABASE (default scrisk), GREMLIN_GRAPH (default dependencies), from the environment or the
.env file given with --env (the chatbot's). Needs: pip install azure-cosmos gremlinpython.

Usage:
    python sync_azure_docs_graph.py --db ~/.sscri/work/azure_scri.db --env ../../chatbot/.env
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from array import array
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_extracts_azure import load_env_file  # noqa: E402

COSMOS_DATABASE = "scrisk"
CONTAINERS = {"advisories": "DocAdvisory", "packages": "DocPackage"}
RETRY_STATUS = {408, 409, 412, 429, 449, 503}
TRIES = 6
WEEK = re.compile(r"^W\d{4}_\d{2}$")      # weekly snapshot label (writers/graph_snapshots.py)

SCHEMA = """
CREATE TABLE DocAdvisory (DocID TEXT PRIMARY KEY, OsvId TEXT NOT NULL, Withdrawn TEXT, Packages TEXT,
                          SearchText TEXT, Embedding BLOB, Json TEXT NOT NULL);
CREATE INDEX ix_DocAdvisory_OsvId ON DocAdvisory (OsvId);
CREATE TABLE DocPackage (DocID TEXT PRIMARY KEY, PackageKey TEXT NOT NULL, Name TEXT, SearchText TEXT,
                         Embedding BLOB, Json TEXT NOT NULL);
CREATE INDEX ix_DocPackage_PackageKey ON DocPackage (PackageKey);
-- No declared column types, like the tables sync_azure_sql.py copies: a typed INTEGER column joined to
-- an untyped PackageVersionID makes SQLite skip the index (0.5 s instead of 5 ms per snapshot).
CREATE TABLE DependencyEdge (SnapshotID NOT NULL, ParentVersionID NOT NULL, ChildVersionID NOT NULL,
                             Requirement, DependencyType,
                             PRIMARY KEY (SnapshotID, ParentVersionID, ChildVersionID));
CREATE INDEX IX_Edge_Child ON DependencyEdge (SnapshotID, ChildVersionID);
"""


def make_id(natural_key: str) -> str:
    """Same as shared/ids.py make_id (copied: the daily job runs outside the repo)."""
    return hashlib.sha256(natural_key.encode("utf-8")).hexdigest()[:32]


def doc_row(doc: dict) -> tuple[dict, bytes | None]:
    """(the document without its vector and Cosmos system fields, the vector as float32 bytes)."""
    vec = doc.get("embedding")
    clean = {k: v for k, v in doc.items() if k != "embedding" and not k.startswith("_")}
    return clean, (array("f", vec).tobytes() if vec else None)


def advisory_rows(docs) -> list[tuple]:
    rows = []
    for d in docs:
        clean, emb = doc_row(d)
        if not clean.get("osvId"):
            raise ValueError(f"advisory document {clean.get('id')!r} has no osvId")
        rows.append((clean["id"], clean["osvId"], clean.get("withdrawn"), json.dumps(clean.get("packages") or []),
                     clean.get("searchText"), emb, json.dumps(clean, ensure_ascii=False)))
    return rows


def package_rows(docs) -> list[tuple]:
    rows = []
    for d in docs:
        clean, emb = doc_row(d)
        if not clean.get("packageKey"):
            raise ValueError(f"package document {clean.get('id')!r} has no packageKey")
        rows.append((clean["id"], clean["packageKey"], clean.get("name"), clean.get("searchText"), emb,
                     json.dumps(clean, ensure_ascii=False)))
    return rows


def edge_rows(edges_by_snapshot: dict[int, list[dict]], version_ids: dict[str, int]) -> tuple[list[tuple], int]:
    """Gremlin DEPENDS_ON edges (dicts with outV, inV, properties) -> DependencyEdge rows.
    Returns (rows, edges whose ends are not in PackageVersion)."""
    rows, unmapped = {}, 0
    for snapshot_id, edges in edges_by_snapshot.items():
        for e in edges:
            parent, child = version_ids.get(e["outV"]), version_ids.get(e["inV"])
            if parent is None or child is None:
                unmapped += 1
                continue
            props = e.get("properties") or {}
            req = props.get("requirement")
            if isinstance(req, list):        # GraphSON may wrap a property as [{"value": ...}]
                req = req[0].get("value") if req and isinstance(req[0], dict) else (req[0] if req else None)
            rows[(snapshot_id, parent, child)] = (snapshot_id, parent, child, req or None, None)
    return list(rows.values()), unmapped


def with_retry(fn, what: str):
    """Call fn(), retrying Cosmos DB's transient statuses (429 and friends)."""
    for attempt in range(TRIES):
        try:
            return fn()
        except Exception as e:
            # Gremlin: GremlinServerError.status_code is the Gremlin status (a throttled request is 500);
            # Cosmos puts the real HTTP status in status_attributes["x-ms-status-code"], so read that
            # first, as writers/graph_writer.py does. The Cosmos NoSQL SDK has status_code = 429 itself.
            attrs = getattr(e, "status_attributes", None) or {}
            status = int(attrs.get("x-ms-status-code", 0) or 0) or getattr(e, "status_code", None)
            if status not in RETRY_STATUS or attempt == TRIES - 1:
                raise RuntimeError(f"{what} failed: {type(e).__name__} (status {status})") from e
            wait_ms = int(attrs.get("x-ms-retry-after-ms", 0) or 0) or 200 * 2 ** attempt
            time.sleep(wait_ms / 1000)


def read_cosmos(endpoint: str, key: str) -> dict[str, list[dict]]:
    from azure.cosmos import CosmosClient

    client = CosmosClient(endpoint, credential=key)
    try:
        db = client.get_database_client(COSMOS_DATABASE)
        out = {}
        for name in CONTAINERS:
            c = db.get_container_client(name)
            out[name] = with_retry(lambda c=c: list(c.query_items("SELECT * FROM c", enable_cross_partition_query=True)),
                                   f"Cosmos {name}")
        return out
    finally:
        client.close() if hasattr(client, "close") else None


def read_gremlin(endpoint: str, key: str, database: str, graph: str, labels: list[str]) -> dict[str, list[dict]]:
    from gremlin_python.driver import client, serializer

    g = client.Client(endpoint, "g", username=f"/dbs/{database}/colls/{graph}", password=key,
                      message_serializer=serializer.GraphSONSerializersV2d0())
    try:
        # g.E().hasLabel(label) returns both ends' vertex ids: ~2 s and ~330 RU for BASE's 3,660 edges
        # (writers/graph_snapshots.py), much cheaper than asking for the ends' versionKeys.
        return {label: with_retry(lambda label=label: g.submit("g.E().hasLabel(label)", {"label": label}).all().result(),
                                  f"Gremlin {label}")
                for label in labels}
    finally:
        g.close()


def snapshot_label(edge_label: str) -> str:
    return edge_label.removeprefix("DEPENDS_ON_")


def write(db: Path, docs: dict[str, list[dict]], edges: dict[str, list[dict]]) -> dict[str, int]:
    conn = sqlite3.connect(db, isolation_level=None)
    try:
        snapshots = dict(conn.execute("SELECT Label, SnapshotID FROM Snapshot").fetchall())
        version_ids = {make_id(k): i for i, k in conn.execute("SELECT PackageVersionID, VersionKey FROM PackageVersion")}
        adv, pkg = advisory_rows(docs["advisories"]), package_rows(docs["packages"])
        # The weekly rollover drops the previous week's edges, but Azure SQL may keep that week live
        # (IsLive = 1). So an older week may be empty; the newest week, BASE and the dated snapshots may not:
        # there, no edges means the graph and Azure SQL are out of step.
        newest = max((s for s in map(snapshot_label, edges) if WEEK.match(s)), default="")
        empty = sorted(label for label, rows in edges.items() if not rows)
        superseded = [s for s in map(snapshot_label, empty) if WEEK.match(s) and s < newest]
        empty = [label for label in empty if snapshot_label(label) not in superseded]
        if empty:
            raise RuntimeError(f"live snapshot(s) with 0 Gremlin edges: {', '.join(empty)}")
        by_snapshot = {snapshots[snapshot_label(label)]: rows for label, rows in edges.items()}
        dep, unmapped = edge_rows(by_snapshot, version_ids)
        if unmapped:
            raise RuntimeError(f"{unmapped} Gremlin edges point at versions missing from PackageVersion: "
                               "Azure SQL and the graph are out of step")
        counts = {"DocAdvisory": len(adv), "DocPackage": len(pkg), "DependencyEdge": len(dep)}
        per_snapshot = {label: len(rows) for label, rows in edges.items()}
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        conn.execute("BEGIN")
        for table in ("DocAdvisory", "DocPackage", "DependencyEdge"):
            conn.execute(f'DROP TABLE IF EXISTS "{table}"')
        for stmt in SCHEMA.strip().split(";"):
            if stmt.strip():
                conn.execute(stmt)
        conn.executemany("INSERT INTO DocAdvisory VALUES (?,?,?,?,?,?,?)", adv)
        conn.executemany("INSERT INTO DocPackage VALUES (?,?,?,?,?,?)", pkg)
        conn.executemany("INSERT INTO DependencyEdge VALUES (?,?,?,?,?)", dep)
        row = conn.execute("SELECT value FROM _mirror_meta WHERE key = 'row_counts'").fetchone()
        all_counts = {**(json.loads(row[0]) if row else {}), **counts}
        conn.executemany("INSERT OR REPLACE INTO _mirror_meta VALUES (?, ?)",
                         [("row_counts", json.dumps(all_counts)),
                          ("docs_graph_downloaded_at", now),
                          ("docs_graph_row_counts", json.dumps({**counts, "edgesBySnapshot": per_snapshot}))])
        conn.execute("COMMIT")
        for s in superseded:
            print(f"WARN: {s} has no Gremlin edges (superseded by {newest}); chatbot paths unavailable for it", flush=True)
        return {**counts, **{f"edges {k}": v for k, v in per_snapshot.items()}}
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def live_labels(db: Path) -> list[str]:
    """Edge labels of the live snapshots only. The weekly rollover drops a retired snapshot's edges
    from the graph but Azure SQL keeps its Snapshot row. With IsLive = 0 it is not read at all; if it
    is still IsLive = 1, write() accepts it with no edges."""
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT Label FROM Snapshot WHERE IsLive = 1 ORDER BY SnapshotID").fetchall()
    finally:
        conn.close()
    if not rows:
        raise RuntimeError("no live snapshot in the Snapshot table")
    return [f"DEPENDS_ON_{label}" for (label,) in rows]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, required=True, help="the SQLite file sync_azure_sql.py just wrote")
    ap.add_argument("--env", type=Path, help=".env file with the Cosmos and Gremlin settings")
    args = ap.parse_args()
    if args.env:
        load_env_file(args.env)
    need = ["COSMOS_ENDPOINT", "COSMOS_KEY", "GREMLIN_ENDPOINT", "GREMLIN_KEY"]
    missing = [n for n in need if not os.environ.get(n)]
    if missing:
        print(f"missing settings: {', '.join(missing)} (use --env path/to/.env)", file=sys.stderr)
        return 2
    db = args.db.expanduser()
    if not db.is_file():
        print(f"no SQLite file at {db}", file=sys.stderr)
        return 2
    t0 = time.time()
    labels = live_labels(db)
    docs = read_cosmos(os.environ["COSMOS_ENDPOINT"], os.environ["COSMOS_KEY"])
    t1 = time.time()
    edges = read_gremlin(os.environ["GREMLIN_ENDPOINT"], os.environ["GREMLIN_KEY"],
                         os.environ.get("GREMLIN_DATABASE") or "scrisk",
                         os.environ.get("GREMLIN_GRAPH") or "dependencies", labels)
    t2 = time.time()
    counts = write(db, docs, edges)
    for k, v in counts.items():
        print(f"  {k}: {v} rows", flush=True)
    print(f"Cosmos ({t1 - t0:.0f} s) + Gremlin ({t2 - t1:.0f} s) -> {db}: "
          f"{counts['DocAdvisory']} advisories, {counts['DocPackage']} packages, {counts['DependencyEdge']} edges")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:   # one clear line in the job log; the traceback names no secret
        print(f"Cosmos/Gremlin export failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
