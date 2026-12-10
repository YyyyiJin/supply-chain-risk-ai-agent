"""Local copy ("mirror") of the Azure SQL tables, so a day of questions never touches Azure SQL.

Azure SQL serverless only auto-pauses when nobody is connected, and every query wakes it up
(and bills it). So instead of querying Azure for each question, the chatbot:

  1. at start-up, checks the local mirror file (SQL_MIRROR_PATH, default data/cache/azure_mirror.db);
  2. if it was not yet downloaded since today's refresh time (SQL_MIRROR_REFRESH_UTC, default 07:30,
     just after the daily 07:00 UTC pipeline), connects to Azure SQL once, copies every table into
     a new SQLite file, swaps it in and closes the Azure connection;
  3. answers every question from that SQLite file. The queries in sql_relational.py run unchanged
     on SQLite, so answers are the same as when reading Azure directly.

Another process may replace the mirror file with a fresh copy (the Mac's daily Tableau job,
tableau/api_refresh, reads Azure once and writes it here). refresh(force=False) notices a newer
downloaded_at on disk and reopens the file without downloading. POST /api/reload does that (and
downloads only if the copy is stale); POST /api/reload?force=1 downloads a fresh copy at once.
If the download fails, the previous copy keeps being used.

Seed (SQL_MIRROR_SEED, default data/seed/azure_seed.db): a ready-made SQLite file with the same
tables. It is copied into the mirror path when there is no copy to fall back to: always in offline
mode (SQL_MIRROR_OFFLINE=true, which never connects to Azure SQL, e.g. while it is paused), and when
a download fails and no earlier copy exists. The table _mirror_meta records where the copy came
from ("azure" or "seed:<file>"); /api/health shows it.
"""
from __future__ import annotations

import datetime as dt
import decimal
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from app.datasources.sql_relational import SqlRelationalStore

log = logging.getLogger(__name__)

META_TABLE = "_mirror_meta"
BATCH = 5000
# Columns worth an index for the joins and lookups in sql_relational.py (plus every *ID column).
INDEXED = {"Label", "VersionKey", "OsvId", "PackageKey", "Name", "NpmUsername", "Relation", "IsLive"}


def _sqlite_value(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()   # what _s() in sql_relational.py returns for Azure values too
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def _ident(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"unexpected table/column name: {name!r}")
    return name


def last_refresh_point(refresh_utc: str, now: dt.datetime | None = None) -> dt.datetime:
    """The most recent occurrence of HH:MM UTC; a copy made before it is out of date."""
    now = now or dt.datetime.now(dt.timezone.utc)
    hh, mm = (int(x) for x in refresh_utc.split(":"))
    point = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return point if point <= now else point - dt.timedelta(days=1)


def downloaded_at(path: str) -> dt.datetime | None:
    if not Path(path).exists():
        return None
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as c:
            row = c.execute(f"SELECT value FROM {META_TABLE} WHERE key = 'downloaded_at'").fetchone()
        return dt.datetime.fromisoformat(row[0]) if row else None
    except sqlite3.Error:
        return None


def _meta(path: str, key: str) -> str | None:
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as c:
            row = c.execute(f"SELECT value FROM {META_TABLE} WHERE key = ?", [key]).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def mirror_source(path: str) -> str | None:
    """'azure', 'seed:<file>', or None when there is no copy. Copies made before the seed existed
    have no 'source' row and came from Azure."""
    if downloaded_at(path) is None:
        return None
    return _meta(path, "source") or "azure"


def copy_seed(seed: str, path: str) -> None:
    """Put a copy of the seed file at `path`, marked as coming from the seed."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".seeding")
    shutil.copyfile(seed, tmp)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    with sqlite3.connect(tmp) as c:
        c.execute(f"CREATE TABLE IF NOT EXISTS {META_TABLE} (key TEXT PRIMARY KEY, value TEXT)")
        c.executemany(f"INSERT OR REPLACE INTO {META_TABLE} VALUES (?, ?)",
                      [("downloaded_at", now), ("source", f"seed:{Path(seed).name}")])
    os.replace(tmp, target)
    log.warning("serving the local copy of Azure SQL from the seed %s", seed)


def download(connect: Callable[[], object], path: str, skip_tables: set[str] = frozenset()) -> dict:
    """Copy every dbo table from the source connection into a new SQLite file at `path`."""
    t0 = time.time()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".downloading")
    tmp.unlink(missing_ok=True)
    src = connect()
    counts: dict[str, int] = {}
    try:
        cur = src.cursor()
        cur.execute("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
                    " WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_SCHEMA = 'dbo' ORDER BY TABLE_NAME")
        tables = [r[0] for r in cur.fetchall() if r[0] not in skip_tables]
        dst = sqlite3.connect(tmp)
        try:
            for table in tables:
                cur = src.cursor()
                cur.execute(f"SELECT * FROM [dbo].[{_ident(table)}]")
                cols = [_ident(d[0]) for d in cur.description]
                dst.execute(f'CREATE TABLE "{table}" ({", ".join(cols)})')
                insert = f'INSERT INTO "{table}" VALUES ({",".join("?" * len(cols))})'
                n = 0
                while True:
                    rows = cur.fetchmany(BATCH)
                    if not rows:
                        break
                    dst.executemany(insert, [tuple(_sqlite_value(v) for v in r) for r in rows])
                    n += len(rows)
                counts[table] = n
                for c in cols:
                    if c.endswith("ID") or c in INDEXED:
                        dst.execute(f'CREATE INDEX "ix_{table}_{c}" ON "{table}" ({c})')
                log.info("mirrored %s: %d rows", table, n)
            dst.execute(f"CREATE TABLE {META_TABLE} (key TEXT PRIMARY KEY, value TEXT)")
            now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            dst.execute(f"INSERT INTO {META_TABLE} VALUES ('downloaded_at', ?)", [now])
            dst.execute(f"INSERT INTO {META_TABLE} VALUES ('source', 'azure')")
            dst.commit()
        finally:
            dst.close()
    finally:
        try:
            src.close()   # close at once: an open session keeps serverless Azure SQL awake
        except Exception:
            pass
    os.replace(tmp, target)
    info = {"tables": counts, "seconds": round(time.time() - t0, 1)}
    log.info("Azure SQL copied to %s in %.1fs (%d tables, %d rows)", target, info["seconds"],
             len(counts), sum(counts.values()))
    return info


class MirroredRelationalStore(SqlRelationalStore):
    """SqlRelationalStore that reads the local SQLite mirror; Azure SQL is only used to refresh it.

    offline=True never calls source_connect: the mirror (or the seed) is served as it is."""

    def __init__(self, source_connect: Callable[[], object] | None, path: str, refresh_utc: str = "07:30",
                 skip_tables: set[str] = frozenset(), seed: str | None = None, offline: bool = False):
        self.path, self.refresh_utc, self.skip_tables = path, refresh_utc, set(skip_tables)
        self.seed, self.offline = seed, offline
        self._source_connect = source_connect
        self._refresh_lock = threading.Lock()
        uri = f"file:{path}?mode=ro"
        super().__init__(lambda: sqlite3.connect(uri, uri=True, check_same_thread=False))
        self._open_at = downloaded_at(path)   # downloaded_at of the copy this process has open
        self.refresh(force=False)
        self._open_at = downloaded_at(path)

    def _seed_exists(self) -> bool:
        return bool(self.seed) and Path(self.seed).is_file()

    def is_stale(self) -> bool:
        if self.offline:
            return False   # nothing to download from
        at = downloaded_at(self.path)
        if at is None or (self.source() or "").startswith("seed:"):
            return True    # try Azure again: a seed is only a stand-in
        return at < last_refresh_point(self.refresh_utc)

    def _use_seed_if_needed(self) -> bool:
        """Offline: copy the seed if there is no copy, or the copy is older than the seed file."""
        if not self._seed_exists():
            return False
        at = downloaded_at(self.path)
        seed_mtime = dt.datetime.fromtimestamp(Path(self.seed).stat().st_mtime, dt.timezone.utc)
        if at is not None and at >= seed_mtime:
            return False
        copy_seed(self.seed, self.path)
        self.reset_connections()
        return True

    def refresh(self, force: bool = True) -> dict:
        """Download a new copy if forced or out of date. Returns what happened, for /api/reload."""
        with self._refresh_lock:
            if self.offline:
                seeded = self._use_seed_if_needed()
                if downloaded_at(self.path) is None:
                    raise RuntimeError(f"SQL_MIRROR_OFFLINE=true but there is no local copy at {self.path} "
                                       f"and no seed at {self.seed}")
                on_disk = downloaded_at(self.path)
                reopened = on_disk != self._open_at
                if reopened:
                    # Replaced on disk by the daily job (single source): reopen it, never download.
                    self.reset_connections()
                    self._open_at = on_disk
                return {"downloaded": False, "offline": True, "seeded": seeded, "reopened": reopened,
                        "source": self.source(), "downloadedAt": self.downloaded_at()}
            if not force and not self.is_stale():
                on_disk = downloaded_at(self.path)
                if on_disk != self._open_at:
                    # Replaced by another process (the daily job): reopen it, no download.
                    self.reset_connections()
                    self._open_at = on_disk
                    return {"downloaded": False, "reopened": True, "source": self.source(),
                            "downloadedAt": self.downloaded_at()}
                return {"downloaded": False, "source": self.source(), "downloadedAt": self.downloaded_at()}
            try:
                info = download(self._source_connect, self.path, self.skip_tables)
            except Exception:
                if downloaded_at(self.path) is None:
                    if not self._seed_exists():
                        raise   # nothing to fall back to
                    log.warning("could not download Azure SQL and there is no earlier copy; using the seed",
                                exc_info=True)
                    copy_seed(self.seed, self.path)
                    self.reset_connections()
                    self._open_at = downloaded_at(self.path)
                else:
                    log.exception("could not refresh the local copy of Azure SQL; using the copy from %s",
                                  self.downloaded_at())
                return {"downloaded": False, "error": True, "source": self.source(),
                        "downloadedAt": self.downloaded_at()}
            self.reset_connections()
            self._open_at = downloaded_at(self.path)
            return {"downloaded": True, "source": "azure", "downloadedAt": self.downloaded_at(), **info}

    def downloaded_at(self) -> str | None:
        at = downloaded_at(self.path)
        return at.isoformat() if at else None

    def source(self) -> str | None:
        return mirror_source(self.path)
