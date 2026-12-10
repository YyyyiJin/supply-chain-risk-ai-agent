#!/usr/bin/env python3
"""Build Tableau extracts (CSV and .hyper) from the local Silver database.

The source is the chatbot module's SQLite database, whose tables follow the
ERD (19 tables). The database is copied to a temporary file first, so the
source is never locked or modified, then the Gold views in
sql/gold_views_sqlite.sql are created as TEMP views and each one is exported.

Usage:
    python build_extracts.py                          # default paths
    python build_extracts.py --db path/to/scri.db --out extracts --no-hyper

Outputs (in --out):
    tables/<name>.csv     the star schema to build reports on (dim_*, bridge_*, fact_*)
    checks/<name>.csv     report-level results computed in SQL, to check Tableau against
    scri_tableau.hyper    the tables/ set in one Tableau extract (needs tableauhyperapi)
    scri_checks.hyper     the checks/ set in one Tableau extract
    manifest.json         row counts, source path and build time
All CSVs are UTF-8 with a header row and ISO dates.
"""

import argparse
import csv
import datetime as dt
import json
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DB = Path("/mnt/project-files/chatbot/data/scri.db")
VIEWS_SQL = HERE / "sql" / "gold_views_sqlite.sql"

# The tables to build reports on: a star schema (dimensions, bridge, facts at
# their natural grain). TABLEAU_GUIDE.md explains every report from these.
# Exported name -> Gold view.
MODEL_TABLES = {
    "dim_snapshot": "gold_dim_snapshot",
    "dim_application": "gold_dim_application",
    "dim_package": "gold_dim_package",
    "dim_package_version": "gold_dim_package_version",
    "dim_advisory": "gold_dim_advisory",
    "bridge_package_maintainer": "gold_bridge_package_maintainer",
    "fact_closure_member": "gold_fact_closure_member",
    "fact_exposure": "gold_fact_exposure",
    "fact_exposure_daily": "gold_staleness_curve",
    "fact_graph_metric": "gold_concentration_version",
    "fact_advisory_fix": "gold_fact_advisory_fix",
    "fact_alert": "gold_alerts",
}

# Report-level results computed in SQL, to check the Tableau calculations
# against (or to use directly as a shortcut).
CHECK_TABLES = {
    "check_snapshot_summary": "gold_snapshot_summary",
    "check_concentration_package": "gold_concentration_package",
    "check_severity_by_snapshot": "gold_severity_by_snapshot",
    "check_disclosure_lead_time": "gold_disclosure_lead_time",
    "check_remediation_lag": "gold_remediation_lag",
    "check_remediation_by_snapshot": "gold_remediation_by_snapshot",
    "check_maintainer_risk": "gold_maintainer_risk",
    "check_maintainer_reach": "gold_maintainer_reach",
}

GROUPS = [("tables", MODEL_TABLES, "scri_tableau.hyper"), ("checks", CHECK_TABLES, "scri_checks.hyper")]

# Columns whose names end like this are typed as dates/timestamps in .hyper.
DATE_SUFFIXES = ("On", "Date")
TIMESTAMP_SUFFIXES = ("At",)


def create_gold_views(conn: sqlite3.Connection) -> None:
    sql = VIEWS_SQL.read_text(encoding="utf-8")
    sql = re.sub(r"\bCREATE VIEW\b", "CREATE TEMP VIEW", sql)
    conn.executescript(sql)


def check_source(conn: sqlite3.Connection) -> list[str]:
    """Return warnings for tables the reports need that are missing or empty."""
    needed = {
        "Snapshot": "every report", "ClosureMember": "every report",
        "AdvisoryAffectedVersion": "every exposure figure", "Advisory": "every exposure figure",
        "ExposureDaily": "staleness curve", "GraphMetric": "concentration (MinDepth, version level)",
        "PackageMaintainer": "maintainer risk", "Alert": "new alerts", "AdvisoryCwe": "CWE list",
    }
    existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    warnings = []
    for table, used_by in needed.items():
        if table not in existing:
            warnings.append(f"table {table} is missing ({used_by})")
            continue
        if conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] == 0:
            warnings.append(f"table {table} is empty ({used_by})")
    if "Snapshot" in existing and not conn.execute("SELECT 1 FROM Snapshot WHERE IsLive = 1").fetchone():
        warnings.append("no snapshot has IsLive = 1, so every report will be empty")
    return warnings


def export_csv(conn: sqlite3.Connection, view: str, path: Path) -> tuple[list[str], list[tuple]]:
    cur = conn.execute(f"SELECT * FROM {view}")
    columns = [d[0] for d in cur.description]
    rows = cur.fetchall()
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)
    return columns, rows


def infer_hyper_type(name: str, values: list):
    from tableauhyperapi import SqlType

    present = [v for v in values if v is not None]
    if name.endswith(DATE_SUFFIXES) and all(isinstance(v, str) for v in present):
        return SqlType.date(), "date"
    if name.endswith(TIMESTAMP_SUFFIXES) and all(isinstance(v, str) for v in present):
        return SqlType.timestamp(), "timestamp"
    if present and all(isinstance(v, int) for v in present):
        return SqlType.big_int(), "int"
    if present and all(isinstance(v, (int, float)) for v in present):
        return SqlType.double(), "float"
    return SqlType.text(), "text"


def convert(value, kind):
    from tableauhyperapi import Date, Timestamp

    if value is None:
        return None
    if kind == "date":
        d = dt.date.fromisoformat(value[:10])
        return Date(d.year, d.month, d.day)
    if kind == "timestamp":
        t = dt.datetime.fromisoformat(value[:19].replace("T", " "))
        return Timestamp(t.year, t.month, t.day, t.hour, t.minute, t.second)
    if kind == "float":
        return float(value)
    if kind == "text":
        return str(value)
    return value


def export_hyper(tables: dict[str, tuple[list[str], list[tuple]]], path: Path) -> None:
    # hyperd.log goes next to the temp file instead of the current folder.
    from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter, NOT_NULLABLE, NULLABLE,
                                 SchemaName, TableDefinition, TableName, Telemetry)

    with HyperProcess(telemetry=Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                      parameters={"log_dir": str(path.parent)}) as hyper:
        with Connection(hyper.endpoint, str(path), CreateMode.CREATE_AND_REPLACE) as conn:
            conn.catalog.create_schema_if_not_exists(SchemaName("Extract"))
            for view, (columns, rows) in tables.items():
                kinds, cols = [], []
                for i, name in enumerate(columns):
                    sql_type, kind = infer_hyper_type(name, [r[i] for r in rows])
                    kinds.append(kind)
                    cols.append(TableDefinition.Column(name, sql_type, NULLABLE))
                table = TableDefinition(TableName("Extract", view), cols)
                conn.catalog.create_table(table)
                with Inserter(conn, table) as ins:
                    ins.add_rows([convert(v, k) for v, k in zip(r, kinds)] for r in rows)
                    ins.execute()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"source SQLite database (default {DEFAULT_DB})")
    ap.add_argument("--out", type=Path, default=HERE / "extracts", help="output folder")
    ap.add_argument("--no-hyper", action="store_true", help="write CSV only")
    args = ap.parse_args()

    if not args.db.exists():
        print(f"Source database not found: {args.db}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        local_db = Path(tmp) / "source.db"
        shutil.copyfile(args.db, local_db)
        conn = sqlite3.connect(local_db)
        warnings = check_source(conn)
        for w in warnings:
            print(f"WARNING: {w}", file=sys.stderr)
        create_gold_views(conn)

        exported = {}
        for folder, mapping, _ in GROUPS:
            (args.out / folder).mkdir(exist_ok=True)
            exported[folder] = {}
            for name, view in mapping.items():
                exported[folder][name] = export_csv(conn, view, args.out / folder / f"{name}.csv")
                print(f"{folder}/{name:30s} {len(exported[folder][name][1]):>8,d} rows")
        conn.close()

    hyper_written = False
    if not args.no_hyper:
        try:
            # Hyper cannot create files on some network or synced folders, so
            # build it in a local temp folder and move it into place.
            with tempfile.TemporaryDirectory() as tmp:
                for folder, _, hyper_name in GROUPS:
                    export_hyper(exported[folder], Path(tmp) / hyper_name)
                    shutil.copyfile(Path(tmp) / hyper_name, args.out / hyper_name)
                    print(f"{hyper_name} written")
            hyper_written = True
        except ImportError:
            print("tableauhyperapi is not installed; CSV only (pip install tableauhyperapi)", file=sys.stderr)

    manifest = {
        "builtAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "sourceDatabase": str(args.db),
        "hyper": hyper_written,
        "warnings": warnings,
        "rowCounts": {f"{folder}/{name}": len(rows)
                      for folder, tables in exported.items() for name, (_, rows) in tables.items()},
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
