#!/usr/bin/env python3
"""Copy every dbo table of Azure SQL into a local SQLite file, in one short read.

After Dec 1 the daily job uses this instead of rebuilding the data from npm + OSV:
    Azure SQL (dbo tables) -> local SQLite -> build_extracts.py -> tableau/extracts/*.csv
so Tableau shows exactly what the Azure pipeline produced, and Azure SQL is touched once a day,
right after the daily pipeline, while the serverless database is already awake.

The SQLite file has the same table and column names as Azure (the 19 ERD tables), so
build_extracts.py and its gold_views_sqlite.sql run on it unchanged. Values are written the way
the local pipeline writes them: 'YYYY-MM-DD HH:MM:SS' timestamps, ISO dates, 1/0 for bits.
The copy is written to <out>.downloading and swapped in only when every table was copied.

Connection: AZURE_SQL_CONNECTION_STRING from the environment or from a .env file (same string the
chatbot uses). Needs: pip install pymssql.

Usage:
    python sync_azure_sql.py --env ../../chatbot/.env --out ~/.sscri/work/azure_scri.db
    python sync_azure_sql.py --skip ExposureDaily        # leave out large tables you do not need
"""

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_extracts_azure import connect, load_env_file, normalize  # noqa: E402

BATCH = 5000
INDEXED = {"Label", "VersionKey", "OsvId", "PackageKey", "Name", "NpmUsername", "Relation", "IsLive"}


def ident(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"unexpected table/column name: {name!r}")
    return name


def copy_tables(src, out: Path, skip: set[str]) -> dict[str, int]:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".downloading")
    tmp.unlink(missing_ok=True)
    cur = src.cursor()
    cur.execute("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
                " WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_SCHEMA = 'dbo' ORDER BY TABLE_NAME")
    tables = [r[0] for r in cur.fetchall() if r[0] not in skip]
    if not tables:
        raise RuntimeError("no dbo tables found in Azure SQL")
    counts: dict[str, int] = {}
    dst = sqlite3.connect(tmp)
    try:
        for table in tables:
            cur = src.cursor()
            cur.execute(f"SELECT * FROM [dbo].[{ident(table)}]")
            cols = [ident(d[0]) for d in cur.description]
            dst.execute(f'CREATE TABLE "{table}" ({", ".join(cols)})')
            insert = f'INSERT INTO "{table}" VALUES ({",".join("?" * len(cols))})'
            n = 0
            while rows := cur.fetchmany(BATCH):
                dst.executemany(insert, [tuple(normalize(v) for v in r) for r in rows])
                n += len(rows)
            for c in cols:
                if c.endswith("ID") or c in INDEXED:
                    dst.execute(f'CREATE INDEX "ix_{table}_{c}" ON "{table}" ({c})')
            counts[table] = n
            print(f"  {table}: {n} rows", flush=True)
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        # _mirror_meta is what the chatbot's sql_mirror.py reads, so this file can also serve as
        # the chatbot's daily copy (chatbot/data/cache/azure_mirror.db) and Azure is read once a day.
        dst.execute("CREATE TABLE _mirror_meta (key TEXT PRIMARY KEY, value TEXT)")
        dst.executemany("INSERT INTO _mirror_meta VALUES (?, ?)",
                        [("downloaded_at", now), ("row_counts", json.dumps(counts))])
        dst.commit()
    finally:
        dst.close()
    os.replace(tmp, out)
    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", type=Path, help=".env file with AZURE_SQL_CONNECTION_STRING")
    ap.add_argument("--out", type=Path, default=Path.home() / ".sscri" / "work" / "azure_scri.db")
    ap.add_argument("--skip", default="", help="comma-separated tables not to copy")
    args = ap.parse_args()
    if args.env:
        load_env_file(args.env)
    conn_str = os.environ.get("AZURE_SQL_CONNECTION_STRING")
    if not conn_str:
        print("AZURE_SQL_CONNECTION_STRING is not set (use --env path/to/.env)", file=sys.stderr)
        return 2
    t0 = time.time()
    src = connect(conn_str)
    try:
        counts = copy_tables(src, args.out.expanduser(), {s.strip() for s in args.skip.split(",") if s.strip()})
    finally:
        src.close()   # close at once: an open session keeps serverless Azure SQL awake
    print(f"Azure SQL -> {args.out}: {len(counts)} tables, {sum(counts.values())} rows, {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
