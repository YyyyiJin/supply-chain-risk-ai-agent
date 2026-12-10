"""sync_azure_docs_graph.py with fakes (no Azure): tables written, ids mapped, all or nothing."""
import json
import sqlite3
import sys
from array import array
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api_refresh" / "scripts" / "tableau"))
import sync_azure_docs_graph as sync  # noqa: E402

VEC = [0.5] * 4


def make_db(path: Path) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE Snapshot (SnapshotID INTEGER, Label TEXT, IsLive INTEGER);
        INSERT INTO Snapshot VALUES (1, 'BASE', 1), (2, 'W2026_49', 1), (3, 'W2026_48', 0);
        CREATE TABLE PackageVersion (PackageVersionID INTEGER, VersionKey TEXT);
        INSERT INTO PackageVersion VALUES (10, 'npm:vite@5.4.9'), (11, 'npm:esbuild@0.21.5'), (12, 'npm:rollup@4.0.0');
        CREATE TABLE _mirror_meta (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO _mirror_meta VALUES ('downloaded_at', '2026-12-03T16:01:00+00:00'),
                                        ('row_counts', '{"Snapshot": 2}');
    """)
    conn.commit()
    conn.close()
    return path


def edge(parent, child, req):
    return {"outV": sync.make_id(parent), "inV": sync.make_id(child), "label": "x",
            "properties": {"requirement": req}}


DOCS = {
    "advisories": [{"id": "a1", "osvId": "GHSA-1", "packages": ["esbuild"], "searchText": "esbuild dev server",
                    "embedding": VEC, "_rid": "x", "_ts": 1, "osv": {"aliases": ["CVE-1"]}, "withdrawn": None}],
    "packages": [{"id": "p1", "packageKey": "npm:esbuild", "name": "esbuild", "embedding": VEC, "_etag": "e"}],
}
EDGES = {"DEPENDS_ON_BASE": [edge("npm:vite@5.4.9", "npm:esbuild@0.21.5", "^0.21.3"),
                             edge("npm:vite@5.4.9", "npm:rollup@4.0.0", "^4.0.0")],
         "DEPENDS_ON_W2026_49": [edge("npm:vite@5.4.9", "npm:esbuild@0.21.5", "^0.21.3")]}


def test_make_id_matches_shared_ids():
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    from shared.ids import make_id

    assert sync.make_id("npm:vite@5.4.9") == make_id("npm:vite@5.4.9")


def test_write_tables_and_meta(tmp_path):
    db = make_db(tmp_path / "m.db")
    counts = sync.write(db, DOCS, EDGES)
    assert counts["DocAdvisory"] == 1 and counts["DocPackage"] == 1 and counts["DependencyEdge"] == 3
    conn = sqlite3.connect(db)
    j, emb = conn.execute("SELECT Json, Embedding FROM DocAdvisory").fetchone()
    doc = json.loads(j)
    assert "embedding" not in doc and "_rid" not in doc and doc["osv"]["aliases"] == ["CVE-1"]
    assert list(array("f", emb)) == VEC
    edges = conn.execute("SELECT SnapshotID, ParentVersionID, ChildVersionID, Requirement FROM DependencyEdge"
                         " ORDER BY 1, 3").fetchall()
    assert edges == [(1, 10, 11, "^0.21.3"), (1, 10, 12, "^4.0.0"), (2, 10, 11, "^0.21.3")]
    meta = dict(conn.execute("SELECT key, value FROM _mirror_meta"))
    assert json.loads(meta["row_counts"]) == {"Snapshot": 2, "DocAdvisory": 1, "DocPackage": 1, "DependencyEdge": 3}
    assert json.loads(meta["docs_graph_row_counts"])["edgesBySnapshot"] == {"DEPENDS_ON_BASE": 2,
                                                                            "DEPENDS_ON_W2026_49": 1}
    assert meta["downloaded_at"] == "2026-12-03T16:01:00+00:00" and meta["docs_graph_downloaded_at"]
    # Running it again replaces the tables, it does not add to them.
    assert sync.write(db, DOCS, EDGES)["DependencyEdge"] == 3


def test_unknown_edge_end_fails_and_leaves_the_file_unchanged(tmp_path):
    db = make_db(tmp_path / "m.db")
    bad = {"DEPENDS_ON_BASE": [edge("npm:vite@5.4.9", "npm:unknown@1.0.0", "1")]}
    with pytest.raises(RuntimeError, match="out of step"):
        sync.write(db, DOCS, bad)
    conn = sqlite3.connect(db)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not tables & {"DocAdvisory", "DocPackage", "DependencyEdge"}
    assert dict(conn.execute("SELECT key, value FROM _mirror_meta"))["row_counts"] == '{"Snapshot": 2}'


def test_document_without_key_fails(tmp_path):
    db = make_db(tmp_path / "m.db")
    with pytest.raises(ValueError):
        sync.write(db, {"advisories": [{"id": "a"}], "packages": []}, {})


def test_retry_on_429_then_give_up():
    calls = []

    class Busy(Exception):
        status_code = 429

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise Busy()
        return "ok"

    sync.time.sleep = lambda s: None
    assert sync.with_retry(flaky, "x") == "ok" and len(calls) == 3

    class Denied(Exception):
        status_code = 401

    with pytest.raises(RuntimeError, match="status 401"):
        sync.with_retry(lambda: (_ for _ in ()).throw(Denied()), "Cosmos advisories")


def test_gremlin_throttle_is_retried():
    # gremlinpython: status_code is the Gremlin status (500), the HTTP 429 is in status_attributes
    calls = []

    class Throttled(Exception):
        status_code = 500
        status_attributes = {"x-ms-status-code": 429, "x-ms-retry-after-ms": "1"}

    def flaky():
        calls.append(1)
        if len(calls) < 2:
            raise Throttled()
        return "ok"

    sync.time.sleep = lambda s: None
    assert sync.with_retry(flaky, "Gremlin DEPENDS_ON_BASE") == "ok" and len(calls) == 2


def test_only_live_snapshots_are_read(tmp_path):
    db = make_db(tmp_path / "m.db")
    assert sync.live_labels(db) == ["DEPENDS_ON_BASE", "DEPENDS_ON_W2026_49"]


def test_live_snapshot_with_no_edges_fails(tmp_path):
    db = make_db(tmp_path / "m.db")
    with pytest.raises(RuntimeError, match="0 Gremlin edges: DEPENDS_ON_W2026_49"):
        sync.write(db, DOCS, {**EDGES, "DEPENDS_ON_W2026_49": []})
    conn = sqlite3.connect(db)
    assert not {r[0] for r in conn.execute("SELECT name FROM sqlite_master")} & {"DependencyEdge"}


def add_week_50(db):
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO Snapshot VALUES (4, 'W2026_50', 1)")
    conn.commit()
    conn.close()


def test_superseded_week_with_no_edges_is_a_warning(tmp_path, capsys):
    db = make_db(tmp_path / "m.db")
    add_week_50(db)
    counts = sync.write(db, DOCS, {**EDGES, "DEPENDS_ON_W2026_49": [],
                                   "DEPENDS_ON_W2026_50": EDGES["DEPENDS_ON_W2026_49"]})
    assert counts["DependencyEdge"] == 3 and counts["edges DEPENDS_ON_W2026_49"] == 0
    assert ("WARN: W2026_49 has no Gremlin edges (superseded by W2026_50); chatbot paths unavailable for it"
            in capsys.readouterr().out)
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT DISTINCT SnapshotID FROM DependencyEdge ORDER BY 1").fetchall() == [(1,), (4,)]


@pytest.mark.parametrize("label", ["DEPENDS_ON_W2026_50", "DEPENDS_ON_BASE"])
def test_newest_week_or_base_with_no_edges_still_fails(tmp_path, label):
    db = make_db(tmp_path / "m.db")
    add_week_50(db)
    edges = {**EDGES, "DEPENDS_ON_W2026_49": [], "DEPENDS_ON_W2026_50": EDGES["DEPENDS_ON_W2026_49"], label: []}
    with pytest.raises(RuntimeError, match=f"0 Gremlin edges: {label}$"):
        sync.write(db, DOCS, edges)
    conn = sqlite3.connect(db)
    assert not {r[0] for r in conn.execute("SELECT name FROM sqlite_master")} & {"DependencyEdge"}
