"""MirrorDocumentStore over a small SQLite file shaped like the daily job's DocAdvisory / DocPackage."""
import json
import sqlite3
from array import array

import pytest

from app.datasources.mirror_documents import MirrorDocumentStore


def vec(*xs):
    return array("f", xs).tobytes()


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "m.db"
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE DocAdvisory (DocID, OsvId, Withdrawn, Packages, SearchText, Embedding, Json);
        CREATE TABLE DocPackage (DocID, PackageKey, Name, SearchText, Embedding, Json);""")
    advs = [("GHSA-1", ["lodash"], "prototype pollution in lodash merge", vec(1, 0, 0), None),
            ("GHSA-2", ["esbuild"], "esbuild dev server reads any file", vec(0, 1, 0), None),
            ("GHSA-3", ["lodash"], "old prototype pollution, withdrawn", vec(1, 0, 0), "2024-01-01")]
    for osv, pkgs, text, emb, wd in advs:
        doc = {"id": osv.lower(), "osvId": osv, "packages": pkgs, "summary": text, "searchText": text,
               "withdrawn": wd, "osv": {"aliases": [f"CVE-{osv[-1]}"], "details": text}}
        c.execute("INSERT INTO DocAdvisory VALUES (?,?,?,?,?,?,?)",
                  (doc["id"], osv, wd, json.dumps(pkgs), text, emb, json.dumps(doc)))
    for key, emb in (("npm:dayjs", vec(0, 0, 1)), ("npm:moment", vec(0, 1, 0))):
        c.execute("INSERT INTO DocPackage VALUES (?,?,?,?,?,?)",
                  (key, key, key[4:], key, emb, json.dumps({"packageKey": key, "name": key[4:]})))
    c.commit()
    c.close()
    return path


class FakeEmbedder:
    def embed(self, texts):
        t = texts[0].lower()
        return [[1.0, 0.0, 0.0] if "pollution" in t else [0.0, 0.0, 1.0] if "date" in t else [0.0, 1.0, 0.0]]


def test_point_reads_and_lookups(db):
    s = MirrorDocumentStore(str(db))
    d = s.advisory("GHSA-1")
    assert d["aliases"] == ["CVE-1"] and d["details"].startswith("prototype")
    assert s.advisory("nope") is None
    assert s.advisories_for_alias("CVE-2") == ["GHSA-2"] and s.advisories_for_alias("GHSA-1") == ["GHSA-1"]
    assert sorted(s.advisories_for_package("lodash")) == ["GHSA-1", "GHSA-3"]
    assert s.package("dayjs")["name"] == "dayjs" and s.package("npm:moment")["name"] == "moment"


def test_hybrid_search_skips_withdrawn_and_filters_packages(db):
    s = MirrorDocumentStore(str(db), lambda: FakeEmbedder())
    hits = s.search_advisories("prototype pollution", top=5)
    assert hits[0].key == "GHSA-1" and "GHSA-3" not in [h.key for h in hits]
    assert [h.key for h in s.search_advisories("prototype pollution", packages=["esbuild"])] == ["GHSA-2"]
    assert s.search_packages("a date library", top=1)[0].key == "npm:dayjs"


def test_full_text_only_without_model(db):
    s = MirrorDocumentStore(str(db), None)
    assert [h.key for h in s.search_advisories("esbuild server")] == ["GHSA-2"]
    assert s.search_packages("anything") == []


def test_clear_cache_rereads_the_file(db):
    s = MirrorDocumentStore(str(db))
    c = sqlite3.connect(db)
    c.execute("DELETE FROM DocAdvisory WHERE OsvId = 'GHSA-2'")
    c.commit()
    c.close()
    assert s.advisory("GHSA-2") is not None
    s.clear_cache()
    assert s.advisory("GHSA-2") is None and s.cache_stats()["mirrorDocuments"]["advisories"] == 2


def test_missing_tables_give_a_clear_error(tmp_path):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    with pytest.raises(RuntimeError, match="SYNC_DOCS_GRAPH"):
        MirrorDocumentStore(str(path))
