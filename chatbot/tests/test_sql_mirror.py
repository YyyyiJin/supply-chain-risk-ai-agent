"""The local copy of Azure SQL (app/datasources/sql_mirror.py), with SQLite standing in for Azure."""
import datetime as dt
import re
import sqlite3
from pathlib import Path

import pytest

from app.datasources.sql_mirror import MirroredRelationalStore, last_refresh_point
from app.datasources.sql_relational import SqlRelationalStore

DB = Path(__file__).resolve().parents[1] / "data" / "scri.db"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="data/scri.db not built")


class _FakeAzureCursor:
    """Accepts the two SQL Server-only bits the download uses."""

    def __init__(self, cur):
        self.cur = cur

    def execute(self, sql, params=()):
        if "INFORMATION_SCHEMA" in sql:
            sql = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        return self.cur.execute(re.sub(r"\[dbo\]\.\[(\w+)\]", r'"\1"', sql), params)

    def fetchall(self):
        return self.cur.fetchall()

    def fetchmany(self, n):
        return self.cur.fetchmany(n)

    @property
    def description(self):
        return self.cur.description


@pytest.fixture
def fake_azure():
    calls = []

    class Conn:
        def __init__(self):
            calls.append(1)
            self.c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)

        def cursor(self):
            return _FakeAzureCursor(self.c.cursor())

        def close(self):
            self.c.close()

    return Conn, calls


def test_mirror_answers_like_the_source(tmp_path, fake_azure):
    connect, calls = fake_azure
    mirror = MirroredRelationalStore(connect, str(tmp_path / "m.db"))
    direct = SqlRelationalStore.sqlite(str(DB))
    snaps = [s.label for s in direct.live_snapshots()]
    assert [s.label for s in mirror.live_snapshots()] == snaps
    for s in snaps:
        assert mirror.snapshot_summary(s) == direct.snapshot_summary(s)
        assert mirror.alerts(s) == direct.alerts(s)
    assert len(calls) == 1


def test_same_day_restart_does_not_connect(tmp_path, fake_azure):
    connect, calls = fake_azure
    MirroredRelationalStore(connect, str(tmp_path / "m.db"))
    again = MirroredRelationalStore(connect, str(tmp_path / "m.db"))
    assert len(calls) == 1 and not again.is_stale()
    assert again.refresh(force=True)["downloaded"] and len(calls) == 2
    assert again.live_snapshots()


def test_failed_refresh_keeps_previous_copy(tmp_path, fake_azure):
    connect, _ = fake_azure
    MirroredRelationalStore(connect, str(tmp_path / "m.db"))

    def down():
        raise RuntimeError("azure unreachable")

    store = MirroredRelationalStore(down, str(tmp_path / "m.db"))
    assert store.refresh(force=True)["error"]
    assert store.live_snapshots()


def test_refresh_point():
    utc = dt.timezone.utc
    assert last_refresh_point("07:30", dt.datetime(2026, 11, 16, 6, 0, tzinfo=utc)) == dt.datetime(2026, 11, 15, 7, 30, tzinfo=utc)
    assert last_refresh_point("07:30", dt.datetime(2026, 11, 16, 8, 0, tzinfo=utc)) == dt.datetime(2026, 11, 16, 7, 30, tzinfo=utc)


def _never_connect():
    raise AssertionError("offline mode must not connect to Azure SQL")


def test_offline_uses_seed_without_connecting(tmp_path):
    store = MirroredRelationalStore(_never_connect, str(tmp_path / "m.db"), seed=str(DB), offline=True)
    assert store.source() == f"seed:{DB.name}" and store.downloaded_at()
    direct = SqlRelationalStore.sqlite(str(DB))
    assert [s.label for s in store.live_snapshots()] == [s.label for s in direct.live_snapshots()]
    assert not store.is_stale()
    assert store.refresh(force=True)["offline"]          # POST /api/reload: still no connection
    again = MirroredRelationalStore(_never_connect, str(tmp_path / "m.db"), seed=str(DB), offline=True)
    assert again.refresh(force=True)["seeded"] is False  # copy is newer than the seed: kept


def test_failed_download_without_copy_falls_back_to_seed(tmp_path):
    def down():
        raise RuntimeError("azure paused")

    store = MirroredRelationalStore(down, str(tmp_path / "m.db"), seed=str(DB))
    assert store.source() == f"seed:{DB.name}"
    assert store.live_snapshots()
    assert store.is_stale()   # a seed is a stand-in: try Azure again next time


def test_failed_download_without_copy_or_seed_raises(tmp_path):
    def down():
        raise RuntimeError("azure paused")

    with pytest.raises(RuntimeError):
        MirroredRelationalStore(down, str(tmp_path / "m.db"), seed=str(tmp_path / "missing.db"))


def test_download_records_azure_source(tmp_path, fake_azure):
    connect, _ = fake_azure
    store = MirroredRelationalStore(connect, str(tmp_path / "m.db"), seed=str(DB))
    assert store.source() == "azure"


def _write_mirror(src: Path, path: Path, at: dt.datetime, live_labels: list[str] | None = None) -> None:
    """A copy as the daily Tableau job writes it (source 'azure'), swapped in like `mv -f`."""
    tmp = path.with_suffix(".new")
    tmp.write_bytes(src.read_bytes())
    with sqlite3.connect(tmp) as c:
        c.execute("DROP TABLE IF EXISTS _mirror_meta")
        c.execute("CREATE TABLE _mirror_meta (key TEXT PRIMARY KEY, value TEXT)")
        c.execute("INSERT INTO _mirror_meta VALUES ('downloaded_at', ?)", [at.isoformat(timespec="seconds")])
        if live_labels is not None:
            c.execute("UPDATE Snapshot SET IsLive = 0")
            c.executemany("UPDATE Snapshot SET IsLive = 1 WHERE Label = ?", [(x,) for x in live_labels])
    tmp.replace(path)


def test_replaced_file_is_reopened_without_downloading(tmp_path):
    def never():
        raise AssertionError("a fresh local copy must not trigger a download")

    path = tmp_path / "m.db"
    now = dt.datetime.now(dt.timezone.utc)
    _write_mirror(DB, path, now)
    store = MirroredRelationalStore(never, str(path))
    before = [s.label for s in store.live_snapshots()]   # opens a connection on the first file
    assert len(before) > 1 and not store.is_stale()

    _write_mirror(DB, path, now + dt.timedelta(seconds=1), live_labels=before[:1])   # the daily job
    result = store.refresh(force=False)
    assert result["reopened"] and not result["downloaded"]
    assert [s.label for s in store.live_snapshots()] == before[:1]
    assert store.refresh(force=False).get("reopened") is None   # nothing new: no reopen


def test_offline_reopens_replaced_file_without_connecting(tmp_path):
    """Single source: the daily job replaces tableau/extracts/scri_azure.db; offline, the chatbot reopens it."""
    path = tmp_path / "m.db"
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)   # stale on purpose: offline never downloads
    _write_mirror(DB, path, now)
    store = MirroredRelationalStore(_never_connect, str(path), offline=True)
    before = [s.label for s in store.live_snapshots()]
    assert len(before) > 1

    _write_mirror(DB, path, now + dt.timedelta(seconds=1), live_labels=before[:1])   # the daily job
    result = store.refresh(force=True)                   # POST /api/reload
    assert result["offline"] and result["reopened"] and not result["downloaded"]
    assert [s.label for s in store.live_snapshots()] == before[:1]
    assert store.downloaded_at() == (now + dt.timedelta(seconds=1)).isoformat(timespec="seconds")
    assert not store.refresh(force=False)["reopened"]    # nothing new: no reopen
