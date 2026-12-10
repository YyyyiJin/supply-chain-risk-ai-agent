# Tableau data module (Gold layer)

This module gives the Analyst everything Tableau needs for the seven reports in the design (F8):
staleness curve, concentration, severity over time, disclosure lead time, remediation lag,
maintainer risk and new alerts, plus KPI tiles.

It reads the Silver tables (the 19 ERD tables), defines the Gold layer on top of them as views, and
exports it as Tableau-ready extracts. Today the source is the local SQLite database built by the
chatbot module; later the same views run in Azure SQL (`sql/gold_views_tsql.sql`) and Tableau
connects there directly.

**Start with [TABLEAU_GUIDE.md](TABLEAU_GUIDE.md):** for every report it lists the tables, how to
connect them, every calculated field with its formula, how to build the sheet, and the numbers you
should see.

```
tableau/
├── TABLEAU_GUIDE.md             # from the tables to every report, with formulas and check values
├── TABLEAU_TABLE_MAP.xlsx       # table paths, table names, fields and the report each feeds
├── build_extracts.py            # SQLite -> Gold views -> CSV + .hyper
├── sql/
│   ├── gold_views_sqlite.sql    # Gold views, SQLite (tested, used by build_extracts.py)
│   ├── gold_views_tsql.sql      # the same views for Azure SQL, schema gold
│   └── azure_tableau_reader.sql # SELECT on schema gold for the read-only login scrisk_reader
├── extracts/                    # generated
│   ├── tables/                  # the 12 tables to build reports on (star schema)
│   ├── checks/                  # report-level results computed in SQL, to check Tableau against
│   ├── scri_tableau.hyper       # tables/ in one Tableau extract
│   ├── scri_checks.hyper        # checks/ in one Tableau extract
│   └── manifest.json            # build time, source, row counts, warnings
└── tests/
    ├── test_gold.py             # checks the views against a small hand-built fixture
    ├── verify_tableau_formulas.py # re-computes every guide formula and compares with checks/
    └── make_table_map.py        # writes TABLEAU_TABLE_MAP.xlsx (paths, tables, fields, report mapping)
```

## 1. Quick start (local, no Azure)

```bash
pip install tableauhyperapi pandas    # tableauhyperapi optional: without it only CSVs are written
python build_extracts.py              # reads /mnt/project-files/chatbot/data/scri.db
python build_extracts.py --db path/to/scri.db --out extracts   # other paths
python tests/test_gold.py             # view logic on the fixture
python tests/verify_tableau_formulas.py   # guide formulas vs. SQL, prints current check values
```

The source database is copied to a temp file before reading, so the chatbot's database is never
locked or changed. Re-run the script whenever the chatbot module rebuilds `scri.db`.

In Tableau Desktop: **Connect → To a File → More…** and pick `extracts/scri_tableau.hyper`
(every table is in it), or **Text file** and the CSVs in `extracts/tables/`.

## 2. The tables and which report each feeds

Reports read only snapshots with `Snapshot.IsLive = 1`, and only advisories with
`Advisory.WithdrawnAt IS NULL` (business rules 10 and 15); both are applied in the tables.

| Table | One row per | Feeds | Silver tables behind it |
|---|---|---|---|
| `fact_exposure` | snapshot x tool x affected version x active advisory | KPI tiles, severity over time, remediation lag | ClosureMember, AdvisoryAffectedVersion, Advisory, Severity |
| `fact_closure_member` | snapshot x tool x installed version | KPI tiles, concentration, maintainer risk, maintainer reach | ClosureMember, PackageVersion, Package |
| `fact_exposure_daily` | snapshot x calculation day | staleness curve | ExposureDaily |
| `fact_graph_metric` | snapshot x version | concentration (depth) | GraphMetric |
| `fact_advisory_fix` | active advisory x affected version | disclosure lead time | AdvisoryAffectedVersion, Advisory |
| `fact_alert` | alert | new alerts | Alert |
| `bridge_package_maintainer` | package x current maintainer | maintainer reach | PackageMaintainer, Maintainer |
| `dim_package` | package | maintainer risk (release date, maintainer count) | Package, PackageVersion |
| `dim_snapshot`, `dim_application`, `dim_package_version`, `dim_advisory` | | labels, sorting, drill-down | Snapshot, Application, PackageVersion, License, Advisory, AdvisoryCwe |

Tables the reports do **not** use: LoadBatch, Watermark and AdvisoryAudit (pipeline control; useful
for an optional "pipeline health" sheet later) and DownloadStat (empty locally; see section 7). The
chatbot's extra `DependencyEdge` table is not needed, because GraphMetric already carries the graph
figures (as the design intends: Tableau never touches the graph).

## 3. Check tables

`extracts/checks/` holds each report's result computed in SQL (`check_snapshot_summary`,
`check_concentration_package`, `check_severity_by_snapshot`, `check_disclosure_lead_time`,
`check_remediation_lag`, `check_remediation_by_snapshot`, `check_maintainer_risk`,
`check_maintainer_reach`). Use them to check a Tableau sheet, or as a shortcut when you do not want
to build the calculation yourself.

## 4. Dashboards

See TABLEAU_GUIDE.md section 11.

## 5. Embedding the chatbot

The chatbot module serves a web page that Tableau can embed:
Dashboard → Objects → **Web Page**, URL = the chatbot address (e.g. `http://localhost:8000` with
Tableau Desktop). On the alerts sheet, add **Dashboard → Actions → Go to URL**, target = the web page
object, run on Select, with this URL (insert the fields with the `>` menu):

```
http://localhost:8000/?embed=1&app=<AppName>&version=<AppVersion>&osv=<OsvId>&snapshot=<WeekLabel>
```

Selecting an alert then asks the chatbot "My project uses {app} {version}. Does {osv} affect me?".
Keep "URL Encode Data Values" ticked so scoped names such as `@angular/cli` are encoded. The same
pattern works from `fact_exposure` (`AppName`, `AppVersion`, `OsvId`, `SnapshotLabel`); for free
text use `?embed=1&q=<text>`. The full parameter list (including `token`) is in the chatbot module's
README, section 3 "Embedding in Tableau".

## 6. Moving to Azure SQL

1. Load the Silver tables in Azure SQL (schema `dbo`, as in the ERD).
2. Run `sql/gold_views_tsql.sql` (creates schema `gold` and the same views, named without the
   `gold_` prefix: `gold.fact_exposure`, `gold.alerts`, ...).
3. Run `sql/azure_tableau_reader.sql`, which grants the team's read-only login `scrisk_reader`
   (PR #6) SELECT on schema `gold`. Tableau connects as `scrisk_reader`.
4. In Tableau: **Connect → Microsoft Azure SQL Database**, server `<name>.database.windows.net`,
   database name, login `scrisk_reader`; pick the `gold` views. Each local extract maps 1:1 to a
   view (mapping in TABLEAU_GUIDE.md section 13), so a workbook built on the extracts can be switched with
   **Data → Replace Data Source**. Use a Tableau extract with a daily refresh, or a live connection.
5. Check: row counts of the Azure views should equal `extracts/manifest.json` when both are built
   from the same data. The T-SQL file was run on SQL Server 2022 with the Azure Silver schema and
   the sample data: all 24 views create, return the same rows as the SQLite views, and each
   view returns in under 2 seconds.

## 7. Known gaps in the local data

- **DownloadStat is empty** (the npm downloads API was not reachable when the local data was built).
  No report needs it; a popularity weight could be added to concentration once it is filled.
- **Package.ScorecardScore / ScorecardDate and PackageVersion.DependentCount are NULL** (no source in
  the design; review issue 4). Not used by any view.
- Closures were resolved with npm locally instead of deps.dev, so counts differ slightly from the
  2 Oct 2026 baseline (e.g. BASE has 157 advisories here, 132 in the baseline).
- ExposureDaily history before the build date is reconstructed (an advisory counts from its
  PublishedAt), not recorded daily. From now on, rebuilding daily adds real history.
- PackageMaintainer has FirstSeenOn = LastSeenOn = the build date, so "current maintainers" is simply
  every recorded pair.
