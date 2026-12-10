#!/usr/bin/env python3
"""Build the Tableau extracts (CSV and .hyper) from the Gold views in Azure SQL.

Same output as build_extracts.py (same folders, file names and columns), but the
source is the `gold` schema in Azure SQL instead of the local SQLite database.
A workbook that reads extracts/tables/*.csv keeps working without any change.

Connection: the same ODBC-style string the chatbot uses, read from the
environment or from a .env file:
    AZURE_SQL_CONNECTION_STRING="Server=tcp:<server>.database.windows.net,1433;Database=<db>;Uid=scrisk_reader;Pwd=<password>;Encrypt=yes;"
It connects with pymssql (pip install pymssql), so no ODBC driver is needed on a Mac.

Usage:
    python build_extracts_azure.py                          # writes ./extracts
    python build_extracts_azure.py --env ../chatbot/.env    # read the string from a .env file
    python build_extracts_azure.py --out /path/to/extracts --no-hyper

Run it once a day after the daily pipeline (it finishes by about 07:05 UTC), so
the database is already awake and one short read uses little of the free allowance.
"""

import argparse
import csv
import datetime as dt
import decimal
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_extracts import export_hyper  # noqa: E402  (same .hyper writer as the local build)

# Exported name -> Azure view (TABLEAU_GUIDE.md section 13).
MODEL_TABLES = {
    "dim_snapshot": "gold.dim_snapshot",
    "dim_application": "gold.dim_application",
    "dim_package": "gold.dim_package",
    "dim_package_version": "gold.dim_package_version",
    "dim_advisory": "gold.dim_advisory",
    "bridge_package_maintainer": "gold.bridge_package_maintainer",
    "fact_closure_member": "gold.fact_closure_member",
    "fact_exposure": "gold.fact_exposure",
    "fact_exposure_daily": "gold.staleness_curve",
    "fact_graph_metric": "gold.concentration_version",
    "fact_advisory_fix": "gold.fact_advisory_fix",
    "fact_alert": "gold.alerts",
}
CHECK_TABLES = {
    "check_snapshot_summary": "gold.snapshot_summary",
    "check_concentration_package": "gold.concentration_package",
    "check_severity_by_snapshot": "gold.severity_by_snapshot",
    "check_disclosure_lead_time": "gold.disclosure_lead_time",
    "check_remediation_lag": "gold.remediation_lag",
    "check_remediation_by_snapshot": "gold.remediation_by_snapshot",
    "check_maintainer_risk": "gold.maintainer_risk",
    "check_maintainer_reach": "gold.maintainer_reach",
}
GROUPS = [("tables", MODEL_TABLES, "scri_tableau.hyper"), ("checks", CHECK_TABLES, "scri_checks.hyper")]


def load_env_file(path: Path) -> None:
    """Set variables from a simple KEY=value .env file (existing variables win)."""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


def parse_connection_string(conn_str: str) -> dict:
    parts = {}
    for item in conn_str.split(";"):
        if "=" in item:
            k, v = item.split("=", 1)
            parts[k.strip().lower()] = v.strip().strip("{}")
    server = parts.get("server") or parts.get("data source") or ""
    server = re.sub(r"^tcp:", "", server, flags=re.I)
    host, _, port = server.partition(",")
    return {
        "server": host,
        "port": port or "1433",
        "user": parts.get("uid") or parts.get("user id"),
        "password": parts.get("pwd") or parts.get("password"),
        "database": parts.get("database") or parts.get("initial catalog"),
    }


def connect(conn_str: str, attempts: int = 4):
    """Connect, retrying while a paused serverless database wakes up (error 40613)."""
    import pymssql

    p = parse_connection_string(conn_str)
    for i in range(attempts):
        try:
            return pymssql.connect(server=p["server"], port=p["port"], user=p["user"], password=p["password"],
                                   database=p["database"], login_timeout=60, tds_version="7.4")
        except pymssql.OperationalError as e:
            if i == attempts - 1:
                raise
            wait = 30 * (i + 1)
            print(f"Connect failed ({str(e)[:120]}); database may be waking up, retry in {wait} s", file=sys.stderr)
            time.sleep(wait)


def normalize(value):
    """Match the local CSVs: ISO dates, 'YYYY-MM-DD HH:MM:SS' timestamps, plain numbers, 1/0 for bits."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.replace(microsecond=0, tzinfo=None).isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def export_view(conn, view: str, path: Path) -> tuple[list[str], list[tuple]]:
    cur = conn.cursor()
    cur.execute(f"SELECT * FROM {view}")
    columns = [d[0] for d in cur.description]
    rows = [tuple(normalize(v) for v in r) for r in cur.fetchall()]
    cur.close()
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)
    return columns, rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=HERE / "extracts", help="output folder")
    ap.add_argument("--env", type=Path, help=".env file that holds AZURE_SQL_CONNECTION_STRING")
    ap.add_argument("--no-hyper", action="store_true", help="write CSV only")
    args = ap.parse_args()

    if args.env:
        load_env_file(args.env)
    conn_str = os.environ.get("AZURE_SQL_CONNECTION_STRING")
    if not conn_str:
        print("AZURE_SQL_CONNECTION_STRING is not set (use --env path/to/.env)", file=sys.stderr)
        return 1

    # Write into a temp folder first, so a failed run never leaves half-updated CSVs.
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "extracts"
        conn = connect(conn_str)
        exported = {}
        try:
            for folder, mapping, _ in GROUPS:
                (stage / folder).mkdir(parents=True)
                exported[folder] = {}
                for name, view in mapping.items():
                    exported[folder][name] = export_view(conn, view, stage / folder / f"{name}.csv")
                    print(f"{folder}/{name:30s} {len(exported[folder][name][1]):>8,d} rows")
        finally:
            conn.close()

        hyper_written = False
        if not args.no_hyper:
            try:
                for folder, _, hyper_name in GROUPS:
                    export_hyper(exported[folder], stage / hyper_name)
                    print(f"{hyper_name} written")
                hyper_written = True
            except ImportError:
                print("tableauhyperapi is not installed; CSV only (pip install tableauhyperapi)", file=sys.stderr)

        manifest = {
            "builtAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "sourceDatabase": "Azure SQL (gold views)",
            "hyper": hyper_written,
            "rowCounts": {f"{folder}/{name}": len(rows)
                          for folder, tables in exported.items() for name, (_, rows) in tables.items()},
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        args.out.mkdir(parents=True, exist_ok=True)
        for item in stage.iterdir():
            target = args.out / item.name
            if item.is_dir():
                target.mkdir(exist_ok=True)
                for f in item.iterdir():
                    shutil.copyfile(f, target / f.name)
            else:
                shutil.copyfile(item, target)
    print(f"Done: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
