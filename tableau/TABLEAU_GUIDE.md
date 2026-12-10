# Tableau guide: from the tables to every report

This guide explains how to build the seven reports of the design (F8), plus the KPI tiles, from the
tables in `extracts/tables/` (one Tableau extract: `extracts/scri_tableau.hyper`). For each report it
gives the tables, how to connect them, the filters, every calculated field with its formula, how to
place the fields, and the numbers you should see, so you can check your workbook.

Every formula here was re-computed in Python from the same tables and compared with an independent
SQL calculation (`tests/verify_tableau_formulas.py`, 27 checks, all passing). The SQL results are in
`extracts/checks/` (`scri_checks.hyper`) if you want to compare or take a shortcut.

Check values below come from the local data built on 26 Oct 2026; they change when the data is rebuilt.
Re-run `python tests/verify_tableau_formulas.py` to print the current ones.

---

## 1. The tables

A star schema: five dimensions, one bridge, six facts. Every fact also carries the readable labels
(`SnapshotLabel`, `AppName`, `PackageName`, `OsvId`, `Severity` ...), so most reports need only one table.

| Table | One row per | Rows | Built from (Silver) |
|---|---|---|---|
| `dim_snapshot` | live snapshot | 8 | Snapshot |
| `dim_application` | tool (the 20 seeds) | 20 | Application, Package |
| `dim_package` | npm package | 2,118 | Package, PackageVersion, PackageMaintainer |
| `dim_package_version` | package version | 6,193 | PackageVersion, Package, License |
| `dim_advisory` | advisory | 918 | Advisory, Severity, AdvisoryCwe |
| `bridge_package_maintainer` | package x current maintainer | 5,038 | PackageMaintainer, Maintainer |
| `fact_closure_member` | snapshot x tool x installed version | 21,630 | ClosureMember |
| `fact_exposure` | snapshot x tool x affected version x active advisory | 3,367 | ClosureMember ⋈ AdvisoryAffectedVersion ⋈ Advisory |
| `fact_exposure_daily` | snapshot x calculation day | 2,920 | ExposureDaily |
| `fact_graph_metric` | snapshot x version (graph figures) | 13,572 | GraphMetric |
| `fact_advisory_fix` | active advisory x affected version | 1,534 | AdvisoryAffectedVersion, Advisory |
| `fact_alert` | alert | 18 | Alert |

Rules already applied in the tables, so you do not filter for them:
- only snapshots with `IsLive = 1` (business rule 10);
- only advisories with `WithdrawnAt IS NULL` in `fact_exposure` and `fact_advisory_fix` (rule 15);
- `fact_exposure` is exactly rule 16: a tool is exposed when a version in its closure has an affected
  row for an active advisory.

Key columns you will use often:

| Column | Meaning |
|---|---|
| `SnapshotKind` | `BASE` (pinned seeds), `DATED` (36MO … CUR), `WEEKLY` (W2026_44) |
| `TimelineOrder` | 1 … 7 in date order for DATED and WEEKLY; 0 for BASE. Sort snapshot axes by it |
| `IsReference` | 1 on the snapshot that "current state" reports use: the newest live week (W2026_44), or CUR if there is none |
| `NextSnapshotDate` | date of the next snapshot on the timeline (empty for BASE and for the newest) |
| `Relation` | `SELF` (the tool itself), `DIRECT`, `INDIRECT` |
| `SeveritySort` | 0 UNKNOWN, 1 LOW, 2 MODERATE, 3 HIGH, 4 CRITICAL. Sort severity by it |

## 2. Connecting in Tableau

1. **Connect → To a File → More… →** `extracts/scri_tableau.hyper` (or **Text file** and pick the CSVs
   in `extracts/tables/`).
2. Build **one data source per fact** (rename it after the fact), and relate dimensions to it only
   when a report needs a field the fact does not already carry. The relationships used in this guide:

| Data source | Base table | Related tables (Tableau relationships, "noodles") |
|---|---|---|
| Exposure | `fact_exposure` | none needed |
| Closure | `fact_closure_member` | `dim_package` on `PackageID`; `fact_graph_metric` on `SnapshotID` = `SnapshotID` **and** `PackageVersionID` = `PackageVersionID` |
| Exposure daily | `fact_exposure_daily` | none |
| Advisory fix | `fact_advisory_fix` | none |
| Maintainer reach | `bridge_package_maintainer` **joined** (inner, physical join: double-click the table) to `fact_closure_member` on `PackageID` | none |
| Alerts | `fact_alert` | none |

Why a physical join for maintainer reach: Tableau cannot combine fields of two related tables in one
row-level formula, and the "sole maintainer" count needs exactly that.

3. Two parameters used by several sheets:
   - **`p Snapshot`**: String, list of values from `SnapshotLabel`, current value `W2026_44`.
     Filter calc: `[Snapshot Selected]` = `[SnapshotLabel] = [p Snapshot]`, put it on Filters = True,
     and **Add to Context** so FIXED LODs respect it (or include `[SnapshotID]` in the LOD, as below).
   - **`p Reference Date`**: Date, value = `SnapshotDate` of the row with `IsReference = 1` in
     `dim_snapshot` (today 2026-10-26). Used by maintainer risk.

LOD convention: every FIXED expression below lists `[SnapshotID]` when the figure is per snapshot, so
it is correct whether or not the snapshot filter is in context.

---

## 3. KPI tiles

**Data sources:** Closure and Exposure. **Filter:** `[Snapshot Selected]` on both (or `IsReference = 1`).

| Calculated field | Data source | Formula |
|---|---|---|
| Applications | Closure | `COUNTD([ApplicationID])` |
| Packages | Closure | `COUNTD([PackageID])` |
| Package Versions | Closure | `COUNTD([PackageVersionID])` |
| Exposed Applications | Exposure | `COUNTD([ApplicationID])` |
| Vulnerable Versions | Exposure | `COUNTD([PackageVersionID])` |
| Advisories | Exposure | `COUNTD([AdvisoryID])` |
| Critical Advisories | Exposure | `COUNTD(IF [Severity] = "CRITICAL" THEN [AdvisoryID] END)` |
| High / Moderate / Low | Exposure | same, with `"HIGH"`, `"MODERATE"`, `"LOW"` |

**Build:** one sheet per number (Text mark), or Measure Names / Measure Values in one row.

**Check (W2026_44):** Applications 20, Packages 1,400, Exposed Applications 2, Advisories 17,
Critical 1, High 11, Moderate 5, Low 0. Compare with `check_snapshot_summary`.

---

## 4. Report 1: Staleness curve (F3)

*Do older dependency trees keep getting worse as new advisories appear?*

**Data source:** Exposure daily. No relationships.

| Calculated field | Formula | Notes |
|---|---|---|
| Latest Calculation Date | `{ FIXED [SnapshotID] : MAX([CalculatedOn]) }` | |
| Is Latest Calculation | `[CalculatedOn] = [Latest Calculation Date]` | the table also has `IsLatestCalculation` |
| Snapshot Age (months) | `DATEDIFF('month', [SnapshotDate], [CalculatedOn])` | optional x-axis |
| Growth Since Start | `SUM([VulnerableVersions]) - LOOKUP(SUM([VulnerableVersions]), FIRST())` | table calc, compute along `CalculatedOn` |

**Build (line chart):** Columns = `CalculatedOn` (exact date, continuous), Rows = `SUM(VulnerableVersions)`
(swap for `VulnerablePackages` or `AdvisoryRecords` with a parameter if you like), Colour = `SnapshotLabel`
(sort by `TimelineOrder`). Filter `SnapshotKind` to DATED and WEEKLY; show BASE separately.

**Bar alternative (today only):** filter `Is Latest Calculation` = True, Columns = `SnapshotLabel` sorted by
`MIN(TimelineOrder)`, Rows = `SUM(VulnerableVersions)`.

`AdvisoryRecords` counts (advisory, version) pairs, the unit the design calls "advisory-to-version pairs".
The history before 26 Oct 2026 is reconstructed (an advisory counts from its publish date).

**Check (latest day):** VulnerablePackages 36MO 82, 24MO 75, 18MO 68, 12MO 72, 6MO 69, CUR 27,
W2026_44 4, BASE 42.

---

## 5. Report 2: Concentration (F4)

*Which packages do most of the 20 tools rest on?*

**Data source:** Closure (`fact_closure_member`, related to `fact_graph_metric` on SnapshotID + PackageVersionID).
**Filters:** `[Snapshot Selected]`; `Relation` ≠ SELF (exclude the tool's own root).

| Calculated field | Formula |
|---|---|
| Apps Above | `COUNTD([ApplicationID])` (with the SELF filter on) |
| Apps Above (LOD) | `{ FIXED [SnapshotID], [PackageID] : COUNTD(IF [Relation] <> "SELF" THEN [ApplicationID] END) }` |
| Apps Above Bucket | `IF [Apps Above (LOD)] >= 10 THEN "10+" ELSEIF [Apps Above (LOD)] >= 5 THEN "5-9" ELSEIF [Apps Above (LOD)] >= 2 THEN "2-4" ELSE "1" END` |
| Packages Under 5+ Apps | `COUNTD(IF [Apps Above (LOD)] >= 5 AND [Relation] <> "SELF" THEN [PackageID] END)` |
| Has Vulnerable Version | `MAX([IsVulnerable])` (1 = at least one installed version has an active advisory) |
| Min Depth | `MIN([MinDepth])` (from `fact_graph_metric`; 1 = a direct dependency of some tool) |

**Build (top-N bar):** Rows = `PackageName`, sorted descending by `Apps Above`; Columns = `Apps Above`;
Colour = `Has Vulnerable Version`; Tooltip = `Min Depth`, `CNTD(AppName)` or `AppName` on Detail.
Add a Top 20 filter on `PackageName` by `Apps Above`. A BAN with `Packages Under 5+ Apps` matches the
design's "88 packages sit under 5 or more apps".

**Version-level variant:** data source `fact_graph_metric` alone: scatter with Columns = `MinDepth`,
Rows = `ApplicationCount`, Colour = `MaxSeverity`, Detail = `VersionKey`.

**Check:** Packages Under 5+ Apps: W2026_44 50, BASE 97 (baseline doc: 88). Top of W2026_44:
semver 10, ms 10, debug 10, picomatch 9, ansi-styles 9. Compare with `check_concentration_package`.

---

## 6. Report 3: Severity over time

*How many critical, high, moderate and low advisories does each snapshot carry?*

**Data source:** Exposure. **Filter:** `SnapshotKind` (keep BASE as its own bar or exclude it).

| Calculated field | Formula |
|---|---|
| Advisories | `COUNTD([AdvisoryID])` |
| Exposed Applications | `COUNTD([ApplicationID])` |
| Share of Snapshot | `COUNTD([AdvisoryID]) / TOTAL(COUNTD([AdvisoryID]))`, table calc computed along `Severity` (optional, 100% stacked) |

**Build (stacked bar):** Columns = `SnapshotLabel` sorted by `MIN(TimelineOrder)`, Rows = `Advisories`,
Colour = `Severity` sorted by `MIN(SeveritySort)` (CRITICAL on top). Labels on.

Count distinct, never SUM: one advisory appears once per tool and version it affects.

**Check:** W2026_44: CRITICAL 1, HIGH 11, MODERATE 5. CUR: 7 / 31 / 24 / 8 (C/H/M/L).
36MO: 14 / 146 / 117 / 45. BASE: 9 / 59 / 65 / 24 (baseline doc: 5 / 52 / 56 / 19). Compare with
`check_severity_by_snapshot`.

---

## 7. Report 4: Disclosure lead time (F5)

*How long did a fix already exist before its advisory was published?*

**Data source:** Advisory fix (`fact_advisory_fix`). One row per advisory x affected version; a fix is
counted once per advisory x package x fixed version, so the first two formulas build that grain.

| Calculated field | Formula |
|---|---|
| Fix Key | `STR([AdvisoryID]) + "|" + STR([PackageID]) + "|" + IFNULL([FixedVersion], "none")` |
| Fix Published (group) | `{ FIXED [AdvisoryID], [PackageID], [FixedVersion] : MIN([FixPublishedOn]) }` |
| Lead Time Days | `DATEDIFF('day', [Fix Published (group)], [AdvisoryPublishedOn])` (positive = fix was out first) |
| Lead Time Category | `IF ISNULL([Fix Published (group)]) THEN "No fix released" ELSEIF [Lead Time Days] > 0 THEN "Fix before advisory" ELSEIF [Lead Time Days] = 0 THEN "Same day" ELSE "Fix after advisory" END` |
| Lead Time Bucket | `IF ISNULL([Fix Published (group)]) THEN "No fix" ELSEIF [Lead Time Days] < 0 THEN "Fix after advisory" ELSEIF [Lead Time Days] = 0 THEN "0 days" ELSEIF [Lead Time Days] <= 7 THEN "1-7 days" ELSEIF [Lead Time Days] <= 30 THEN "8-30 days" ELSEIF [Lead Time Days] <= 180 THEN "31-180 days" ELSEIF [Lead Time Days] <= 365 THEN "181-365 days" ELSE "Over 1 year" END` |
| Fixes | `COUNTD([Fix Key])` |
| Median Lead Time | `MEDIAN({ FIXED [Fix Key] : MIN([Lead Time Days]) })` |

**Build:** bar chart, Columns = `Lead Time Bucket` (sort manually in the order above), Rows = `Fixes`,
Colour = `Severity`. Or a dot plot: Columns = `Lead Time Days` (dimension, continuous), Rows = `Severity`,
Detail = `Fix Key`. Filter `InReferenceSnapshot = 1` to keep only versions the tools install now.

**Check:** Fixes by category: Fix before advisory 547, Same day 61, Fix after advisory 43,
No fix released 13; median Lead Time Days 5. Compare with `check_disclosure_lead_time`.

---

## 8. Report 5: Remediation lag (F5)

*How long did the tools take to move to a fixed version after the advisory, across snapshots?*

Two sheets from the Exposure data source.

### 8a. Lag per tool and advisory

The timeline is the DATED and WEEKLY snapshots (BASE is pinned, so it is left out). For each tool x
advisory: when it was first and last exposed, the next snapshot after that (when the fix had been
adopted), and the clock start, which is when the advisory was public **and** a fix existed. Snapshots
are months apart, so the lag is a range: at least `Lag Days Min`, at most `Lag Days Max`.

| Calculated field | Formula |
|---|---|
| On Timeline | `[SnapshotKind] <> "BASE"` |
| Pair Key | `STR([ApplicationID]) + "|" + STR([AdvisoryID])` |
| First Exposed | `{ FIXED [ApplicationID], [AdvisoryID] : MIN(IF [On Timeline] THEN [SnapshotDate] END) }` |
| Last Exposed | `{ FIXED [ApplicationID], [AdvisoryID] : MAX(IF [On Timeline] THEN [SnapshotDate] END) }` |
| Fix Published (pair) | `{ FIXED [ApplicationID], [AdvisoryID] : MIN(IF [On Timeline] THEN [FixPublishedOn] END) }` |
| Clock Start | `IF NOT ISNULL([Fix Published (pair)]) AND [Fix Published (pair)] > [AdvisoryPublishedOn] THEN [Fix Published (pair)] ELSE [AdvisoryPublishedOn] END` |
| First Clear | `{ FIXED [ApplicationID], [AdvisoryID] : MAX(IF [On Timeline] AND [SnapshotDate] = [Last Exposed] THEN [NextSnapshotDate] END) }` |
| Remediation Status | `IF ISNULL([First Clear]) THEN "Still exposed" ELSEIF [First Clear] <= [Clock Start] THEN "Moved on before fix or advisory" ELSE "Remediated" END` |
| Lag Days Min | `IF [First Clear] > [Clock Start] THEN MAX(0, DATEDIFF('day', [Clock Start], [Last Exposed])) END` |
| Lag Days Max | `IF [First Clear] > [Clock Start] THEN DATEDIFF('day', [Clock Start], [First Clear]) END` |
| Days Open So Far | `IF ISNULL([First Clear]) THEN DATEDIFF('day', [Clock Start], [Last Exposed]) END` |
| Pairs | `COUNTD([Pair Key])` |

"Still exposed" means exposed in the newest snapshot (its `NextSnapshotDate` is empty). "Moved on before
fix or advisory" means the tool had already upgraded past the version before the clock started.

**Filter:** `First Exposed` is not null (pairs exposed only in BASE drop out).

**Build:**
- Status overview: Columns = `Remediation Status`, Rows = `Pairs`.
- Range per tool (Gantt): Rows = `AppName`, `OsvId`; Columns = `MIN(Lag Days Min)`; Mark = Gantt Bar,
  Size = `MIN([Lag Days Max]) - MIN([Lag Days Min])`; Colour = `Severity`; filter Status = Remediated.
- One bar per tool: `Median Lag Min` = `MEDIAN({ INCLUDE [Pair Key] : MIN([Lag Days Min]) })` and
  `Median Lag Max` likewise; the INCLUDE makes each pair count once.
- Distribution: box plot of `MIN(Lag Days Max)` per `AppName` with `Pair Key` on Detail.

**Check:** Pairs: Remediated 702, Moved on before fix or advisory 241, Still exposed 17; median
Lag Days Max of remediated pairs 63. Compare row by row with `check_remediation_lag`.

### 8b. Remediation compared across snapshots

Per snapshot: how many exposures already had a published fix at that date, and for how long. A tool x
advisory pair can have several rows (several affected versions), so averages are taken per pair.

| Calculated field | Formula |
|---|---|
| Pair Fix Available | `{ FIXED [SnapshotID], [ApplicationID], [AdvisoryID] : MAX([FixAvailableAtSnapshot]) }` |
| Pair Days Fix Available | `{ FIXED [SnapshotID], [ApplicationID], [AdvisoryID] : MAX([DaysFixAvailableAtSnapshot]) }` |
| Pair Rows | `{ FIXED [SnapshotID], [ApplicationID], [AdvisoryID] : COUNT([AdvisoryID]) }` |
| Pair Disclosed After | `{ FIXED [SnapshotID], [ApplicationID], [AdvisoryID] : MIN([DisclosedAfterSnapshot]) }` |
| Exposure Pairs | `COUNTD([Pair Key])` |
| Pairs With Fix Available | `COUNTD(IF [Pair Fix Available] = 1 THEN [Pair Key] END)` |
| Pairs Disclosed After Snapshot | `COUNTD(IF [Pair Disclosed After] = 1 THEN [Pair Key] END)` |
| Avg Days Fix Available | `SUM(IF [Pair Fix Available] = 1 THEN [Pair Days Fix Available] / [Pair Rows] END) / [Pairs With Fix Available]` |

Dividing by `Pair Rows` makes each pair count once in the sum, so the average is per pair, not per row.

**Build:** two sheets side by side (not a dual axis, the scales differ): Columns = `SnapshotLabel` sorted
by `MIN(TimelineOrder)`; left, bars = `Pairs With Fix Available` and `Exposure Pairs`; right, line =
`Avg Days Fix Available`.

**Check:** CUR: 96 pairs, 20 with fix, avg 342.9 days. W2026_44: 17, 15, 469.9. 36MO: 665, 2, 777.5.
Compare with `check_remediation_by_snapshot`.

---

## 9. Report 6: Maintainer risk (F4)

*Which widely used packages rest on one maintainer, or have had no release in 24 months?*

### 9a. Package risk

**Data source:** Closure, related to `dim_package` on `PackageID`. **Filters:** `IsReference = 1`
(or `[Snapshot Selected]`), `Relation` ≠ SELF.

Row-level fields on `dim_package` (they use only `dim_package` columns and the parameter):

| Calculated field | Formula |
|---|---|
| Days Since Last Release | `DATEDIFF('day', [LastReleaseOn], [p Reference Date])` |
| Months Since Last Release | `[Days Since Last Release] / 30.4375` |
| Is Single Maintainer | `[CurrentMaintainerCount] = 1` |
| Is No Release 24m | `[Days Since Last Release] >= 731` |
| Risk Category | `IF [CurrentMaintainerCount] = 0 THEN "No maintainer data" ELSEIF [CurrentMaintainerCount] = 1 AND [Days Since Last Release] >= 731 THEN "Single maintainer and no release in 24 months" ELSEIF [CurrentMaintainerCount] = 1 THEN "Single maintainer" ELSEIF [Days Since Last Release] >= 731 THEN "No release in 24 months" ELSE "No flag" END` |

Measures from the closure table:

| Calculated field | Formula |
|---|---|
| Apps Using | `COUNTD([ApplicationID])` |
| Packages | `COUNTD([PackageID])` |
| Is Widely Used | `COUNTD([ApplicationID]) >= 5` (aggregate; use as a filter on the package sheet) |

**Build (scatter):** Detail = `PackageName`; Columns = `AVG(Months Since Last Release)`; Rows = `Apps Using`;
Colour = `Risk Category`; reference line at 24 on the x-axis. **Table:** Rows = `Risk Category`,
`PackageName`; measures `Apps Using`, `MIN(CurrentMaintainerCount)`; filter `Is Widely Used` = True and
Risk Category ≠ "No flag".

**Check (W2026_44):** `Packages` by Risk Category: Single maintainer 604, No flag 417, Single maintainer
and no release in 24 months 214, No release in 24 months 146, No maintainer data 1. Widely used and
flagged: 35 packages. Compare with `check_maintainer_risk`.

### 9b. Maintainer reach: "which tools would break if this one maintainer disappeared?"

**Data source:** Maintainer reach (`bridge_package_maintainer` inner-joined to `fact_closure_member`
on `PackageID`). **Filters:** `IsReference = 1`, `Relation` ≠ SELF.

| Calculated field | Formula |
|---|---|
| Applications Reached | `COUNTD([ApplicationID])` |
| Applications Reached As Sole Maintainer | `COUNTD(IF [PackageMaintainerCount] = 1 THEN [ApplicationID] END)` |
| Sole Maintainer Packages | `COUNTD(IF [PackageMaintainerCount] = 1 THEN [PackageID] END)` |

**Build:** Rows = `NpmUsername` sorted descending by `Applications Reached As Sole Maintainer`, Top 20;
Columns = that measure; Tooltip = `Sole Maintainer Packages`, `Applications Reached`.

**Check (W2026_44):** sole-maintainer reach: sindresorhus 15, isaacs 11, lukeed 10, types 9,
alexeyraspopov 7. Compare with `check_maintainer_reach`.

---

## 10. Report 7: New alerts (F7)

*Which tools became newly exposed this week, and by which path?*

**Data source:** Alerts (`fact_alert`). **Filter:** `IsCurrentWeek = 1`.

| Calculated field | Formula |
|---|---|
| Days Since Created | `DATEDIFF('day', [CreatedAt], TODAY())` |
| Open Alerts | `SUM([IsOpen])` |
| Alerts | `COUNTD([AlertID])` |

**Build (table):** Rows = `Status`, `AppVersionLabel`, `VersionKey`, `OsvId`, `Severity`, `FixedVersion`,
`DependencyPath`, `CreatedOn`. Sort by `StatusSort`, then `SeveritySort` descending. Colour `Status`
(NEW, ACK, RESOLVED, WITHDRAWN). BANs: `Alerts`, `Open Alerts`.

**Actions:**
- URL action to `<OsvUrl>` to open the advisory.
- Go to URL action into the embedded chatbot (README section 5):
  `http://localhost:8000/?embed=1&app=<AppName>&version=<AppVersion>&osv=<OsvId>&snapshot=<WeekLabel>`.

**Check:** 18 alerts in W2026_44, all NEW.

---

## 11. Suggested dashboards

1. **Overview:** KPI tiles, staleness curve, severity over time; `p Snapshot` drives the tiles.
2. **Where the risk sits:** concentration top 20, maintainer-risk scatter, maintainer reach.
3. **Fix timing:** lead-time histogram, remediation status and ranges, remediation across snapshots.
4. **This week:** alerts table plus the chatbot in a Web Page object.

A step-by-step version in Chinese, with a preview image of every sheet, is in `walkthrough/WALKTHROUGH_zh.md`.

## 12. Common mistakes

- Using SUM instead of COUNTD on IDs. The facts repeat an advisory for every tool and version it touches.
- Forgetting `Relation` ≠ SELF in concentration and maintainer reports: every tool would count itself.
- Sorting snapshots alphabetically (12MO, 18MO, 24MO …). Sort by `MIN(TimelineOrder)`.
- A dimension filter with a FIXED LOD that does not list `[SnapshotID]`: the LOD ignores the filter
  unless the filter is added to context.
- Mixing fields from two related tables in one row-level formula: Tableau refuses it. Aggregate both
  sides, or use a physical join as in maintainer reach.

## 13. When the data moves to Azure SQL

Each table here is a view in schema `gold` in Azure SQL (`sql/gold_views_tsql.sql`). The names map as:

| Local table | Azure SQL view |
|---|---|
| `dim_*`, `fact_exposure`, `fact_closure_member`, `fact_advisory_fix`, `bridge_package_maintainer` | `gold.<same name>` |
| `fact_exposure_daily` | `gold.staleness_curve` |
| `fact_graph_metric` | `gold.concentration_version` |
| `fact_alert` | `gold.alerts` |
| `check_<name>` | `gold.<name>` |

Columns are identical, so **Data → Replace Data Source** keeps every calculated field in this guide working.
