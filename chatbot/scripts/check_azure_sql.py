"""Check that the chatbot's machine can reach Azure SQL with the read-only login (plan: "Connection to
Azure SQL checked with scrisk_reader ... from the chatbot").

Read-only: it runs SELECT statements only. The password is asked for and never printed.

    .venv/bin/pip install pymssql
    .venv/bin/python scripts/check_azure_sql.py
    .venv/bin/python scripts/check_azure_sql.py --columns   # also writes azure_columns.csv

pymssql is used here because it needs no system ODBC driver on a Mac. The chatbot itself uses pyodbc with
ODBC Driver 18 (installed on Azure App Service); same server, login and database.
"""
import getpass
import os
import sys

SERVER = os.environ.get("SQL_SERVER", "<your-sql-server>.database.windows.net")
DATABASE = os.environ.get("SQL_DATABASE", "<your-database>")
USER = os.environ.get("SQL_USER", "scrisk_reader")

# The Silver tables in the chatbot's schema (data/schema.sql).
EXPECTED = ["Advisory", "AdvisoryAffectedVersion", "AdvisoryAudit", "AdvisoryCwe", "Alert", "Application",
            "ClosureMember", "DependencyEdge", "DownloadStat", "ExposureDaily", "GraphMetric", "License",
            "LoadBatch", "Maintainer", "Package", "PackageMaintainer", "PackageVersion", "Severity", "Snapshot",
            "Watermark"]


def main() -> int:
    try:
        import pymssql
    except ImportError:
        print("pymssql is missing: run  .venv/bin/pip install pymssql")
        return 2
    password = getpass.getpass(f"Password for {USER}: ")
    try:
        conn = pymssql.connect(server=SERVER, user=USER, password=password, database=DATABASE,
                               login_timeout=30, tds_version="7.4")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  could not connect: {exc}")
        if "40613" in str(exc):
            print("The database is waking up from auto-pause (serverless). Wait about a minute and run again.")
            return 1
        print("Check: password (Key Vault secret sql-readonly-connection), and the SQL server firewall "
              "has your current IP.")
        return 1
    cur = conn.cursor()
    cur.execute("SELECT SUSER_SNAME(), DB_NAME(), SYSUTCDATETIME()")
    login, db, now = cur.fetchone()
    print(f"OK    connected as {login} to {db} at {now:%Y-%m-%d %H:%M} UTC")

    cur.execute("SELECT s.name, t.name FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id")
    tables = {(s, t) for s, t in cur.fetchall()}
    print(f"OK    {len(tables)} tables visible")
    for name in EXPECTED:
        if ("dbo", name) not in tables:
            print(f"MISS  dbo.{name} not found (name may differ in the team's script)")
            continue
        cur.execute(f"SELECT COUNT(*) FROM dbo.[{name}]")
        print(f"      dbo.{name:<24} {cur.fetchone()[0]:>10,} rows")
    extra = sorted(f"{s}.{t}" for s, t in tables if s == "dbo" and t not in EXPECTED)
    if extra:
        print("      other dbo tables: " + ", ".join(extra))

    cur.execute("SELECT COUNT(*) FROM sys.views v JOIN sys.schemas s ON s.schema_id = v.schema_id "
                "WHERE s.name = 'gold'")
    gold = cur.fetchone()[0]
    print(f"{'OK  ' if gold else 'INFO'}  gold views visible: {gold}" +
          ("" if gold else " (not created yet, or no SELECT on schema gold)"))
    if "--columns" in sys.argv:
        import csv
        cur.execute("SELECT TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION, COLUMN_NAME, DATA_TYPE, IS_NULLABLE "
                    "FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA IN ('dbo', 'gold') "
                    "ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION")
        rows = cur.fetchall()
        with open("azure_columns.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["schema", "table", "position", "column", "type", "nullable"])
            w.writerows(rows)
        print(f"OK    {len(rows)} columns written to azure_columns.csv (names and types only, no data)")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
