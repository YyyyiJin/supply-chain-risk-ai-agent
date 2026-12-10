#!/usr/bin/env python3
"""Write TABLEAU_TABLE_MAP.xlsx: where each Tableau table lives, its fields, and
which report (Tableau sketch) uses which field and how.

The report-to-field mapping below mirrors TABLEAU_GUIDE.md. Every table and field
it names is checked against the CSV headers in extracts/tables/, so the workbook
cannot list a field that does not exist.

Run after build_extracts.py:  python tests/make_table_map.py
"""

import csv
import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
TABLES_DIR = ROOT / "extracts" / "tables"
OUT = ROOT / "TABLEAU_TABLE_MAP.xlsx"
CSV_PATH = "/mnt/project-files/tableau/extracts/tables/{}.csv"
HYPER = "/mnt/project-files/tableau/extracts/scri_tableau.hyper"

# Table catalogue: name -> (Azure SQL view, grain, Silver source, keys / relationships)
TABLES = {
    "dim_snapshot": ("gold.dim_snapshot", "live snapshot", "Snapshot",
                     "PK SnapshotID; joins every fact on SnapshotID"),
    "dim_application": ("gold.dim_application", "tool (one of the 20 seeds)", "Application, Package",
                        "PK ApplicationID"),
    "dim_package": ("gold.dim_package", "npm package", "Package, PackageVersion, PackageMaintainer",
                    "PK PackageID; related to fact_closure_member on PackageID"),
    "dim_package_version": ("gold.dim_package_version", "package version", "PackageVersion, Package, License",
                            "PK PackageVersionID"),
    "dim_advisory": ("gold.dim_advisory", "advisory", "Advisory, Severity, AdvisoryCwe, AdvisoryAffectedVersion",
                     "PK AdvisoryID"),
    "bridge_package_maintainer": ("gold.bridge_package_maintainer", "package x current maintainer",
                                  "PackageMaintainer, Maintainer",
                                  "Inner (physical) join to fact_closure_member on PackageID"),
    "fact_closure_member": ("gold.fact_closure_member", "snapshot x tool x installed version", "ClosureMember",
                            "Relate dim_package on PackageID; fact_graph_metric on SnapshotID + PackageVersionID"),
    "fact_exposure": ("gold.fact_exposure", "snapshot x tool x affected version x active advisory",
                      "ClosureMember, AdvisoryAffectedVersion, Advisory, Severity", "Self-contained (labels included)"),
    "fact_exposure_daily": ("gold.staleness_curve", "snapshot x calculation day", "ExposureDaily",
                            "Self-contained"),
    "fact_graph_metric": ("gold.concentration_version", "snapshot x version (graph figures)", "GraphMetric",
                          "Related to fact_closure_member on SnapshotID + PackageVersionID"),
    "fact_advisory_fix": ("gold.fact_advisory_fix", "active advisory x affected version",
                          "AdvisoryAffectedVersion, Advisory", "Self-contained"),
    "fact_alert": ("gold.alerts", "alert", "Alert, Snapshot, Advisory, PackageVersion, Application",
                   "Self-contained"),
}

# Reports in the order of the requirements page ("A · Tableau reports for the Analyst").
REPORTS = [
    ("0", "KPI tiles", "Big numbers (BAN) for the selected snapshot", "§3"),
    ("1", "Staleness curve", "Line: vulnerable versions per day, one line per snapshot", "§4"),
    ("2", "Concentration", "Bar: packages ranked by how many of the 20 tools sit above them", "§5"),
    ("3", "Severity over time", "Stacked bar: advisories per snapshot by severity", "§6"),
    ("4", "Disclosure lead time", "Histogram: days a fix existed before its advisory", "§7"),
    ("5a", "Remediation lag", "Gantt / box plot: days for a tool to adopt the fix", "§8a"),
    ("5b", "Remediation across snapshots", "Bars + line: exposures with a fix available, per snapshot", "§8b"),
    ("6a", "Maintainer risk", "Scatter: months since last release vs. tools using the package", "§9a"),
    ("6b", "Maintainer reach", "Bar: tools reached by each sole maintainer", "§9b"),
    ("7", "New alerts", "Table: this week's alerts with dependency path", "§10"),
]

# (report id, table, field, Tableau role, calculated field / how it is used)
FIELD_USE = [
    # 0 KPI tiles
    ("0", "fact_closure_member", "SnapshotLabel", "Filter (p Snapshot)", "Snapshot Selected = [SnapshotLabel] = [p Snapshot]"),
    ("0", "fact_closure_member", "ApplicationID", "Measure", "Applications = COUNTD([ApplicationID])"),
    ("0", "fact_closure_member", "PackageID", "Measure", "Packages = COUNTD([PackageID])"),
    ("0", "fact_closure_member", "PackageVersionID", "Measure", "Package Versions = COUNTD([PackageVersionID])"),
    ("0", "fact_exposure", "SnapshotLabel", "Filter (p Snapshot)", "Snapshot Selected"),
    ("0", "fact_exposure", "ApplicationID", "Measure", "Exposed Applications = COUNTD([ApplicationID])"),
    ("0", "fact_exposure", "PackageVersionID", "Measure", "Vulnerable Versions = COUNTD([PackageVersionID])"),
    ("0", "fact_exposure", "AdvisoryID", "Measure", "Advisories = COUNTD([AdvisoryID])"),
    ("0", "fact_exposure", "Severity", "Calc input", 'Critical Advisories = COUNTD(IF [Severity]="CRITICAL" THEN [AdvisoryID] END); same for HIGH/MODERATE/LOW'),
    # 1 Staleness curve
    ("1", "fact_exposure_daily", "CalculatedOn", "Columns (exact date, continuous)", "Latest Calculation Date = { FIXED [SnapshotID] : MAX([CalculatedOn]) }"),
    ("1", "fact_exposure_daily", "VulnerableVersions", "Rows (SUM)", "Main measure; Growth Since Start = SUM - LOOKUP(SUM, FIRST())"),
    ("1", "fact_exposure_daily", "VulnerablePackages", "Rows (SUM), alternative", ""),
    ("1", "fact_exposure_daily", "AdvisoryRecords", "Rows (SUM), alternative", "Counts (advisory, version) pairs"),
    ("1", "fact_exposure_daily", "SnapshotLabel", "Colour", "One line per snapshot"),
    ("1", "fact_exposure_daily", "TimelineOrder", "Sort", "Sort SnapshotLabel by MIN(TimelineOrder)"),
    ("1", "fact_exposure_daily", "SnapshotKind", "Filter", "Keep DATED + WEEKLY; show BASE separately"),
    ("1", "fact_exposure_daily", "SnapshotDate", "Calc input", "Snapshot Age (months) = DATEDIFF('month',[SnapshotDate],[CalculatedOn])"),
    ("1", "fact_exposure_daily", "SnapshotID", "LOD key", "Latest Calculation Date"),
    ("1", "fact_exposure_daily", "IsLatestCalculation", "Filter (bar variant)", "1 = today's figures only"),
    # 2 Concentration
    ("2", "fact_closure_member", "PackageName", "Rows", "Sort descending by Apps Above; Top 20 filter"),
    ("2", "fact_closure_member", "ApplicationID", "Columns (measure)", "Apps Above = COUNTD([ApplicationID])"),
    ("2", "fact_closure_member", "Relation", "Filter (<> SELF)", "Exclude the tool's own root; also inside Apps Above (LOD)"),
    ("2", "fact_closure_member", "SnapshotLabel", "Filter (p Snapshot)", "Snapshot Selected"),
    ("2", "fact_closure_member", "SnapshotID", "LOD key", "Apps Above (LOD) = { FIXED [SnapshotID],[PackageID] : COUNTD(IF [Relation]<>\"SELF\" THEN [ApplicationID] END) }"),
    ("2", "fact_closure_member", "PackageID", "LOD key / measure", "Packages Under 5+ Apps = COUNTD(IF [Apps Above (LOD)]>=5 AND [Relation]<>\"SELF\" THEN [PackageID] END)"),
    ("2", "fact_closure_member", "IsVulnerable", "Colour", "Has Vulnerable Version = MAX([IsVulnerable])"),
    ("2", "fact_closure_member", "AppName", "Detail / Tooltip", "Which tools sit above the package"),
    ("2", "fact_graph_metric", "SnapshotID", "Relationship key", "fact_closure_member.SnapshotID = fact_graph_metric.SnapshotID"),
    ("2", "fact_graph_metric", "PackageVersionID", "Relationship key", "fact_closure_member.PackageVersionID = fact_graph_metric.PackageVersionID"),
    ("2", "fact_graph_metric", "MinDepth", "Tooltip", "Min Depth = MIN([MinDepth]) (relationship on SnapshotID + PackageVersionID)"),
    ("2", "fact_graph_metric", "ApplicationCount", "Rows (version-level scatter)", "Variant: Columns = MinDepth, Rows = ApplicationCount"),
    ("2", "fact_graph_metric", "MaxSeverity", "Colour (version-level scatter)", ""),
    ("2", "fact_graph_metric", "VersionKey", "Detail (version-level scatter)", ""),
    # 3 Severity over time
    ("3", "fact_exposure", "SnapshotLabel", "Columns", "Sort by MIN(TimelineOrder)"),
    ("3", "fact_exposure", "TimelineOrder", "Sort", ""),
    ("3", "fact_exposure", "AdvisoryID", "Rows (measure)", "Advisories = COUNTD([AdvisoryID]) (never SUM)"),
    ("3", "fact_exposure", "Severity", "Colour", "Sort by MIN(SeveritySort), CRITICAL on top"),
    ("3", "fact_exposure", "SeveritySort", "Sort", ""),
    ("3", "fact_exposure", "SnapshotKind", "Filter", "BASE as its own bar or excluded"),
    ("3", "fact_exposure", "ApplicationID", "Tooltip", "Exposed Applications = COUNTD([ApplicationID])"),
    # 4 Disclosure lead time
    ("4", "fact_advisory_fix", "AdvisoryID", "Calc input / LOD key", 'Fix Key = STR([AdvisoryID])+"|"+STR([PackageID])+"|"+IFNULL([FixedVersion],"none")'),
    ("4", "fact_advisory_fix", "PackageID", "Calc input / LOD key", "Fix Key; Fix Published (group)"),
    ("4", "fact_advisory_fix", "FixedVersion", "Calc input / LOD key", "Fix Key; Fix Published (group)"),
    ("4", "fact_advisory_fix", "FixPublishedOn", "Calc input", "Fix Published (group) = { FIXED [AdvisoryID],[PackageID],[FixedVersion] : MIN([FixPublishedOn]) }"),
    ("4", "fact_advisory_fix", "AdvisoryPublishedOn", "Calc input", "Lead Time Days = DATEDIFF('day',[Fix Published (group)],[AdvisoryPublishedOn])"),
    ("4", "fact_advisory_fix", "Severity", "Colour", ""),
    ("4", "fact_advisory_fix", "InReferenceSnapshot", "Filter (optional)", "1 = versions the tools install now"),
    ("4", "fact_advisory_fix", "OsvId", "Tooltip", ""),
    # 5a Remediation lag
    ("5a", "fact_exposure", "SnapshotKind", "Calc input", 'On Timeline = [SnapshotKind] <> "BASE"'),
    ("5a", "fact_exposure", "ApplicationID", "LOD key", 'Pair Key = STR([ApplicationID])+"|"+STR([AdvisoryID])'),
    ("5a", "fact_exposure", "AdvisoryID", "LOD key", "Pair Key; all { FIXED [ApplicationID],[AdvisoryID] : … } fields"),
    ("5a", "fact_exposure", "SnapshotDate", "Calc input", "First Exposed / Last Exposed = { FIXED app, adv : MIN/MAX(IF [On Timeline] THEN [SnapshotDate] END) }"),
    ("5a", "fact_exposure", "NextSnapshotDate", "Calc input", "First Clear = { FIXED app, adv : MAX(IF [On Timeline] AND [SnapshotDate]=[Last Exposed] THEN [NextSnapshotDate] END) }"),
    ("5a", "fact_exposure", "FixPublishedOn", "Calc input", "Fix Published (pair) = { FIXED app, adv : MIN(IF [On Timeline] THEN [FixPublishedOn] END) }"),
    ("5a", "fact_exposure", "AdvisoryPublishedOn", "Calc input", "Clock Start = later of advisory published and fix published"),
    ("5a", "fact_exposure", "AppName", "Rows", ""),
    ("5a", "fact_exposure", "OsvId", "Rows / Detail", ""),
    ("5a", "fact_exposure", "Severity", "Colour", ""),
    # 5b Remediation across snapshots
    ("5b", "fact_exposure", "SnapshotLabel", "Columns", "Sort by MIN(TimelineOrder)"),
    ("5b", "fact_exposure", "TimelineOrder", "Sort", ""),
    ("5b", "fact_exposure", "SnapshotID", "LOD key", "All { FIXED [SnapshotID],[ApplicationID],[AdvisoryID] : … } fields"),
    ("5b", "fact_exposure", "FixAvailableAtSnapshot", "Calc input", "Pair Fix Available = { FIXED snap, app, adv : MAX([FixAvailableAtSnapshot]) }"),
    ("5b", "fact_exposure", "DaysFixAvailableAtSnapshot", "Calc input", "Avg Days Fix Available = SUM(IF fix THEN [Pair Days Fix Available]/[Pair Rows] END) / [Pairs With Fix Available]"),
    ("5b", "fact_exposure", "DisclosedAfterSnapshot", "Calc input", "Pairs Disclosed After Snapshot"),
    ("5b", "fact_exposure", "ApplicationID", "LOD key", "Pair Key"),
    ("5b", "fact_exposure", "AdvisoryID", "LOD key", "Pair Key; Pair Rows = { FIXED snap, app, adv : COUNT([AdvisoryID]) }"),
    # 6a Maintainer risk
    ("6a", "fact_closure_member", "IsReference", "Filter (= 1)", "Current state = newest live week"),
    ("6a", "fact_closure_member", "Relation", "Filter (<> SELF)", ""),
    ("6a", "fact_closure_member", "ApplicationID", "Rows (measure)", "Apps Using = COUNTD([ApplicationID]); Is Widely Used = COUNTD(...) >= 5"),
    ("6a", "fact_closure_member", "PackageID", "Measure", "Packages = COUNTD([PackageID]) per Risk Category"),
    ("6a", "dim_snapshot", "IsReference", "Parameter source", "Find the row with IsReference = 1 …"),
    ("6a", "dim_snapshot", "SnapshotDate", "Parameter source", "… and set p Reference Date to its SnapshotDate (2026-10-26 now)"),
    ("6a", "dim_package", "PackageID", "Relationship key", "fact_closure_member.PackageID = dim_package.PackageID"),
    ("6a", "dim_package", "PackageName", "Detail", ""),
    ("6a", "dim_package", "LastReleaseOn", "Calc input", "Days Since Last Release = DATEDIFF('day',[LastReleaseOn],[p Reference Date]); Months = /30.4375"),
    ("6a", "dim_package", "CurrentMaintainerCount", "Calc input", "Is Single Maintainer = [CurrentMaintainerCount] = 1; Risk Category"),
    # 6b Maintainer reach
    ("6b", "bridge_package_maintainer", "NpmUsername", "Rows", "Top 20 by Applications Reached As Sole Maintainer"),
    ("6b", "bridge_package_maintainer", "PackageMaintainerCount", "Calc input", "Applications Reached As Sole Maintainer = COUNTD(IF [PackageMaintainerCount]=1 THEN [ApplicationID] END)"),
    ("6b", "bridge_package_maintainer", "PackageID", "Join key", "Inner join to fact_closure_member; Sole Maintainer Packages"),
    ("6b", "fact_closure_member", "ApplicationID", "Columns (measure)", "Applications Reached = COUNTD([ApplicationID])"),
    ("6b", "fact_closure_member", "IsReference", "Filter (= 1)", ""),
    ("6b", "fact_closure_member", "Relation", "Filter (<> SELF)", ""),
    # 7 New alerts
    ("7", "fact_alert", "IsCurrentWeek", "Filter (= 1)", "The live week only"),
    ("7", "fact_alert", "Status", "Rows / Colour", "NEW, ACK, RESOLVED, WITHDRAWN"),
    ("7", "fact_alert", "StatusSort", "Sort", ""),
    ("7", "fact_alert", "AppVersionLabel", "Rows", "e.g. vite@5.4.9"),
    ("7", "fact_alert", "VersionKey", "Rows", "The affected version"),
    ("7", "fact_alert", "OsvId", "Rows", ""),
    ("7", "fact_alert", "Severity", "Rows", "Sort by SeveritySort descending"),
    ("7", "fact_alert", "SeveritySort", "Sort", ""),
    ("7", "fact_alert", "FixedVersion", "Rows", ""),
    ("7", "fact_alert", "DependencyPath", "Rows", "tool > … > affected version"),
    ("7", "fact_alert", "CreatedOn", "Rows", ""),
    ("7", "fact_alert", "CreatedAt", "Calc input", "Days Since Created = DATEDIFF('day',[CreatedAt],TODAY())"),
    ("7", "fact_alert", "IsOpen", "Measure", "Open Alerts = SUM([IsOpen])"),
    ("7", "fact_alert", "AlertID", "Measure", "Alerts = COUNTD([AlertID])"),
    ("7", "fact_alert", "OsvUrl", "URL action", "Open the advisory on osv.dev"),
    ("7", "fact_alert", "AppName", "URL action (chatbot)", "…/?embed=1&app=<AppName>&version=<AppVersion>&osv=<OsvId>&snapshot=<WeekLabel>"),
    ("7", "fact_alert", "AppVersion", "URL action (chatbot)", ""),
    ("7", "fact_alert", "WeekLabel", "URL action (chatbot)", ""),
]

# Field descriptions (shared by name across tables).
DESCRIPTIONS = {
    "SnapshotID": "Snapshot key", "SnapshotLabel": "BASE, CUR, 6MO, 12MO, 18MO, 24MO, 36MO or W<yyyy>_<ww>",
    "SnapshotType": "Type as stored in Snapshot", "SnapshotKind": "BASE (pinned seeds), DATED or WEEKLY",
    "SnapshotDate": "Date the snapshot's trees were resolved for",
    "TimelineOrder": "1..n in date order for DATED/WEEKLY; 0 for BASE. Sort snapshot axes by it",
    "NextSnapshotDate": "Date of the next snapshot on the timeline (empty for BASE and the newest)",
    "NextSnapshotLabel": "Label of the next snapshot on the timeline",
    "IsFrozen": "1 = dated snapshot, never re-resolved", "IsLive": "1 = loaded and checked (always 1 here)",
    "IsReference": "1 = snapshot used for current-state reports (newest live week, else CUR)",
    "ApplicationID": "Tool key (one of the 20 seeds)", "AppName": "Tool name, e.g. vite",
    "AppPackageKey": "npm:<name> of the tool", "Category": "Seed category (Build tools, Frameworks …)",
    "BaseVersion": "Pinned version in BASE", "RemovedAt": "Set when the tool left the scope",
    "IsActive": "1 = tool still in scope", "AppVersion": "Tool's own version in that snapshot",
    "AppVersionLabel": "<tool>@<version>, e.g. vite@5.4.9",
    "PackageID": "Package key", "PackageKey": "npm:<name>", "PackageName": "npm package name",
    "IsScoped": "1 = scoped name (@org/name)", "Description": "npm description", "RepositoryUrl": "Source repository",
    "FirstPublishedOn": "First npm publish", "LastPublishedOn": "Last npm publish (registry)",
    "LastReleaseOn": "Last release: registry last publish, else newest stored version",
    "IsApplication": "1 = the package is one of the 20 tools",
    "CurrentMaintainerCount": "Maintainers in the latest npm document", "NpmUrl": "npmjs.com page",
    "PackageVersionID": "Version key", "VersionKey": "npm:<name>@<version>", "Version": "Version string",
    "PublishedOn": "Publish date", "IsDeprecated": "1 = deprecated on npm", "License": "SPDX expression",
    "ActiveAdvisoryCount": "Active advisories affecting the version",
    "IsVulnerable": "1 = at least one active advisory affects the version",
    "Relation": "SELF (the tool itself), DIRECT or INDIRECT dependency", "IsBundled": "1 = bundled dependency",
    "AdvisoryID": "Advisory key", "OsvId": "Advisory id as published, e.g. GHSA-67mh-4wv8-2f99",
    "RecordType": "GHSA, CVE, MAL …", "Summary": "Advisory title",
    "Severity": "UNKNOWN, LOW, MODERATE, HIGH, CRITICAL", "SeveritySort": "0 UNKNOWN … 4 CRITICAL",
    "MaxSeverity": "Highest severity among the version's active advisories",
    "CvssScore": "CVSS base score", "CvssVector": "CVSS vector", "ModifiedOn": "Last OSV modification",
    "WithdrawnOn": "Withdrawal date", "IsWithdrawn": "1 = withdrawn (excluded from exposure)",
    "CweList": "Weakness types, e.g. CWE-79", "AffectedPackages": "Packages the advisory names",
    "AffectedStoredVersions": "Stored versions inside its affected ranges", "OsvUrl": "osv.dev page",
    "AdvisoryPublishedOn": "Advisory publish date", "FixedVersion": "First version with the fix",
    "FixPublishedOn": "Publish date of the fixed version",
    "InReferenceSnapshot": "1 = the affected version is installed in the reference snapshot",
    "FixAvailableAtSnapshot": "1 = the fix was already published on the snapshot date",
    "DaysFixAvailableAtSnapshot": "Days the fix had been out on the snapshot date",
    "DisclosedAfterSnapshot": "1 = advisory published after the snapshot date (installed before anyone knew)",
    "CalculatedOn": "Day the exposure was calculated", "IsLatestCalculation": "1 = the newest calculation day",
    "VulnerablePackages": "Packages with an affected installed version", "VulnerableVersions": "Affected installed versions",
    "AdvisoryRecords": "(advisory, version) pairs", "ApplicationCount": "Tools above the version (graph)",
    "MinDepth": "Shortest path from a tool (1 = direct dependency)", "ComputedAt": "When the graph figure was computed",
    "MaintainerID": "Maintainer key", "NpmUsername": "npm username",
    "PackageMaintainerCount": "Current maintainers of that package (1 = sole maintainer)",
    "AlertID": "Alert key", "Status": "NEW, ACK, RESOLVED or WITHDRAWN", "StatusSort": "1 NEW … 4 WITHDRAWN",
    "IsOpen": "1 = NEW or ACK", "CreatedAt": "When the alert was raised", "CreatedOn": "Date raised",
    "DaysSinceCreated": "Days since raised (at build time)", "WeekLabel": "Week the alert was raised in",
    "IsCurrentWeek": "1 = the live week", "DependencyPath": "tool > … > affected version",
}

CHECKS = [
    ("check_snapshot_summary", "gold.snapshot_summary", "0"), ("check_concentration_package", "gold.concentration_package", "2"),
    ("check_severity_by_snapshot", "gold.severity_by_snapshot", "3"), ("check_disclosure_lead_time", "gold.disclosure_lead_time", "4"),
    ("check_remediation_lag", "gold.remediation_lag", "5a"), ("check_remediation_by_snapshot", "gold.remediation_by_snapshot", "5b"),
    ("check_maintainer_risk", "gold.maintainer_risk", "6a"), ("check_maintainer_reach", "gold.maintainer_reach", "6b"),
]

HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
HEAD_FONT = Font(bold=True, color="FFFFFF")
BAND_FILL = PatternFill("solid", fgColor="EEF3F8")


def sheet(wb, title, header, rows, widths, band_col=None):
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(vertical="center", wrap_text=True)
    band, last = False, None
    for r in rows:
        ws.append(list(r))
        if band_col is not None and r[band_col] != last:
            band, last = not band, r[band_col]
        for c in ws[ws.max_row]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
            if band_col is not None and band:
                c.fill = BAND_FILL
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def main() -> int:
    headers = {t: next(csv.reader(open(TABLES_DIR / f"{t}.csv", encoding="utf-8"))) for t in TABLES}
    counts = json.loads((ROOT / "extracts" / "manifest.json").read_text())["rowCounts"]

    errors = [f"{t}.{f}" for _, t, f, _, _ in FIELD_USE if f not in headers.get(t, [])]
    errors += [f for t in headers for f in headers[t] if f not in DESCRIPTIONS]
    if errors:
        print("Unknown or undescribed fields:", ", ".join(errors), file=sys.stderr)
        return 1

    report_name = {rid: name for rid, name, _, _ in REPORTS}
    used_by = {}
    for rid, t, f, _, _ in FIELD_USE:
        used_by.setdefault((t, f), []).append(rid)

    wb = Workbook()
    wb.remove(wb.active)

    # Sheet 1: tables
    rows = []
    for i, (t, (azure, grain, silver, keys)) in enumerate(TABLES.items(), 1):
        reports = sorted({rid for (tt, _), rids in used_by.items() if tt == t for rid in rids},
                         key=lambda r: [x[0] for x in REPORTS].index(r))
        needed = [f for f in headers[t] if (t, f) in used_by]
        rows.append((i, t, CSV_PATH.format(t), f'{HYPER}  →  Extract."{t}"', azure, grain,
                     counts[f"tables/{t}"], "; ".join(f"{r} {report_name[r]}" for r in reports) or "Optional: labels and drill-down, not needed by the reports",
                     ", ".join(needed) or "(none required)", keys, silver))
    sheet(wb, "1 Tables 表清单",
          ["#", "Table name 表名", "Local CSV path 本地路径", "Hyper file → table", "Azure SQL view (later)",
           "One row per 粒度", "Rows 行数", "Reports 对应看板", "Fields needed 需要的字段", "Keys / relationships 关系", "Silver tables 来源表"],
          rows, [4, 26, 52, 52, 26, 30, 9, 34, 60, 44, 34])

    # Sheet 2: report -> table -> field
    order = [x[0] for x in REPORTS]
    meta = {rid: (chart, sec) for rid, _, chart, sec in REPORTS}
    rows = []
    for rid, t, f, role, calc in sorted(FIELD_USE, key=lambda x: order.index(x[0])):
        rows.append((rid, report_name[rid], meta[rid][0], t, f, role, calc, meta[rid][1]))
    sheet(wb, "2 Report mapping 看板映射",
          ["#", "Report 看板", "Chart 示意图", "Table 表", "Field 字段", "Tableau role 用法", "Calculated field / formula 计算", "Guide 文档章节"],
          rows, [5, 24, 40, 26, 26, 26, 80, 9], band_col=0)

    # Sheet 3: field dictionary
    rows = []
    for t in TABLES:
        for f in headers[t]:
            rids = used_by.get((t, f), [])
            rows.append((t, f, DESCRIPTIONS[f], "Yes" if rids else "",
                         "; ".join(f"{r} {report_name[r]}" for r in sorted(set(rids), key=order.index))))
    sheet(wb, "3 Fields 字段字典", ["Table 表", "Field 字段", "Meaning 含义", "Needed 必需", "Used by 用于"],
          rows, [26, 28, 70, 9, 50], band_col=0)

    # Sheet 4: check tables
    rows = [(c, f"/mnt/project-files/tableau/extracts/checks/{c}.csv",
             f'/mnt/project-files/tableau/extracts/scri_checks.hyper  →  Extract."{c}"', azure,
             counts[f"checks/{c}"], f"{rid} {report_name[rid]}") for c, azure, rid in CHECKS]
    sheet(wb, "4 Check tables 核对表",
          ["Table 表名", "Local CSV path 本地路径", "Hyper file → table", "Azure SQL view", "Rows 行数", "Checks report 核对哪张图"],
          rows, [32, 60, 62, 30, 9, 30])

    wb.save(OUT)
    print(f"{OUT} written: {len(TABLES)} tables, {len(FIELD_USE)} field uses, "
          f"{sum(len(h) for h in headers.values())} fields")
    return 0


if __name__ == "__main__":
    sys.exit(main())
