-- Gold layer for Tableau: Azure SQL / SQL Server (T-SQL) dialect.
--
-- Same views, columns and rules as sql/gold_views_sqlite.sql, created in
-- schema gold over the Silver tables in schema dbo. Run once after the 19
-- tables exist; run again (it drops and recreates) whenever this file changes.
-- If your Silver tables are not in dbo, replace "dbo." throughout.
--
-- Tested on SQL Server 2022 with the Azure Silver schema and the sample data:
-- all 24 views create and return the same rows as the SQLite version.
-- Lists built with STRING_AGG are sorted alphabetically.

IF SCHEMA_ID('gold') IS NULL EXEC('CREATE SCHEMA gold AUTHORIZATION dbo');
GO

DROP VIEW IF EXISTS gold.alerts, gold.maintainer_reach, gold.maintainer_risk, gold.remediation_by_snapshot,
    gold.remediation_lag, gold.disclosure_lead_time, gold.severity_by_snapshot, gold.concentration_version,
    gold.concentration_package, gold.staleness_curve, gold.snapshot_summary, gold.bridge_package_maintainer,
    gold.fact_advisory_fix, gold.fact_closure_member, gold.fact_exposure,
    gold.dim_advisory, gold.dim_package_version, gold.dim_package, gold.dim_application, gold.dim_snapshot,
    gold.vulnerable_version, gold.current_maintainer, gold.app_version, gold.ref_snapshot;
GO

-- ---------------------------------------------------------------------------
-- Helpers
-- ---------------------------------------------------------------------------

CREATE VIEW gold.ref_snapshot AS
SELECT SnapshotID, Label, AsOfDate
FROM (
    SELECT SnapshotID, Label, CAST(AsOfDate AS date) AS AsOfDate,
           ROW_NUMBER() OVER (
               ORDER BY CASE WHEN Label LIKE 'W%' THEN 0 WHEN Label = 'CUR' THEN 1 ELSE 2 END,
                        AsOfDate DESC) AS rn
    FROM dbo.Snapshot
    WHERE IsLive = 1 AND Label <> 'BASE'
) x
WHERE rn = 1;
GO

CREATE VIEW gold.app_version AS
SELECT cm.SnapshotID, cm.ApplicationID, pv.Version AS AppVersion
FROM dbo.ClosureMember cm
JOIN dbo.PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
WHERE cm.Relation = 'SELF';
GO

CREATE VIEW gold.current_maintainer AS
SELECT x.PackageID, x.MaintainerID, m.NpmUsername
FROM (
    SELECT pm.PackageID, pm.MaintainerID, COALESCE(pm.LastSeenOn, '19000101') AS SeenOn,
           MAX(COALESCE(pm.LastSeenOn, '19000101')) OVER (PARTITION BY pm.PackageID) AS LatestSeenOn
    FROM dbo.PackageMaintainer pm
) x
JOIN dbo.Maintainer m ON m.MaintainerID = x.MaintainerID
WHERE x.SeenOn = x.LatestSeenOn;
GO

CREATE VIEW gold.vulnerable_version AS
SELECT aav.PackageVersionID,
       COUNT(*)           AS ActiveAdvisoryCount,
       MAX(sev.SortOrder) AS MaxSeveritySort
FROM dbo.AdvisoryAffectedVersion aav
JOIN dbo.Advisory a   ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
JOIN dbo.Severity sev ON sev.SeverityID = a.SeverityID
GROUP BY aav.PackageVersionID;
GO

-- ---------------------------------------------------------------------------
-- Dimensions
-- ---------------------------------------------------------------------------

CREATE VIEW gold.dim_snapshot AS
SELECT s.SnapshotID,
       s.Label AS SnapshotLabel,
       s.SnapshotType,
       CASE WHEN s.Label = 'BASE' THEN 'BASE'
            WHEN s.Label LIKE 'W%' THEN 'WEEKLY'
            ELSE 'DATED' END AS SnapshotKind,
       CAST(s.AsOfDate AS date) AS SnapshotDate,
       CASE WHEN s.Label = 'BASE' THEN 0
            ELSE ROW_NUMBER() OVER (PARTITION BY CASE WHEN s.Label = 'BASE' THEN 1 ELSE 0 END
                                    ORDER BY s.AsOfDate) END AS TimelineOrder,
       CASE WHEN s.Label <> 'BASE' THEN CAST(LEAD(s.AsOfDate) OVER (
            PARTITION BY CASE WHEN s.Label = 'BASE' THEN 1 ELSE 0 END ORDER BY s.AsOfDate) AS date) END AS NextSnapshotDate,
       CASE WHEN s.Label <> 'BASE' THEN LEAD(s.Label) OVER (
            PARTITION BY CASE WHEN s.Label = 'BASE' THEN 1 ELSE 0 END ORDER BY s.AsOfDate) END AS NextSnapshotLabel,
       CAST(s.IsFrozen AS int) AS IsFrozen,
       CAST(s.IsLive AS int)   AS IsLive,
       CASE WHEN s.SnapshotID = (SELECT SnapshotID FROM gold.ref_snapshot) THEN 1 ELSE 0 END AS IsReference
FROM dbo.Snapshot s
WHERE s.IsLive = 1;
GO

CREATE VIEW gold.dim_application AS
SELECT a.ApplicationID,
       p.Name       AS AppName,
       p.PackageKey AS AppPackageKey,
       a.Category,
       (SELECT av.AppVersion FROM gold.app_version av
        JOIN dbo.Snapshot s ON s.SnapshotID = av.SnapshotID AND s.Label = 'BASE'
        WHERE av.ApplicationID = a.ApplicationID) AS BaseVersion,
       a.RemovedAt,
       CASE WHEN a.RemovedAt IS NULL THEN 1 ELSE 0 END AS IsActive
FROM dbo.Application a
JOIN dbo.Package p ON p.PackageID = a.PackageID;
GO

CREATE VIEW gold.dim_package AS
SELECT p.PackageID,
       p.PackageKey,
       p.Name AS PackageName,
       CASE WHEN p.Name LIKE '@%' THEN 1 ELSE 0 END AS IsScoped,
       p.Description,
       p.RepositoryUrl,
       CAST(p.FirstPublishedAt AS date) AS FirstPublishedOn,
       CAST(p.LastPublishedAt AS date)  AS LastPublishedOn,
       CAST(COALESCE(p.LastPublishedAt,
                     (SELECT MAX(pv.PublishedAt) FROM dbo.PackageVersion pv WHERE pv.PackageID = p.PackageID)) AS date) AS LastReleaseOn,
       CASE WHEN EXISTS (SELECT 1 FROM dbo.Application a WHERE a.PackageID = p.PackageID) THEN 1 ELSE 0 END AS IsApplication,
       (SELECT COUNT(*) FROM gold.current_maintainer cm WHERE cm.PackageID = p.PackageID) AS CurrentMaintainerCount,
       CONCAT('https://www.npmjs.com/package/', p.Name) AS NpmUrl
FROM dbo.Package p;
GO

CREATE VIEW gold.dim_package_version AS
SELECT pv.PackageVersionID,
       pv.VersionKey,
       pv.PackageID,
       p.Name AS PackageName,
       pv.Version,
       CAST(pv.PublishedAt AS date) AS PublishedOn,
       CAST(pv.IsDeprecated AS int) AS IsDeprecated,
       l.SpdxExpression AS License,
       COALESCE(vv.ActiveAdvisoryCount, 0) AS ActiveAdvisoryCount,
       CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END AS IsVulnerable
FROM dbo.PackageVersion pv
JOIN dbo.Package p ON p.PackageID = pv.PackageID
LEFT JOIN dbo.License l ON l.LicenseID = pv.LicenseID
LEFT JOIN gold.vulnerable_version vv ON vv.PackageVersionID = pv.PackageVersionID;
GO

CREATE VIEW gold.dim_advisory AS
SELECT a.AdvisoryID,
       a.OsvId,
       a.RecordType,
       a.Summary,
       sev.Name      AS Severity,
       sev.SortOrder AS SeveritySort,
       a.CvssScore,
       a.CvssVector,
       CAST(a.PublishedAt AS date) AS PublishedOn,
       CAST(a.ModifiedAt AS date)  AS ModifiedOn,
       CAST(a.WithdrawnAt AS date) AS WithdrawnOn,
       CASE WHEN a.WithdrawnAt IS NULL THEN 0 ELSE 1 END AS IsWithdrawn,
       (SELECT STRING_AGG(c.CweId, ', ') WITHIN GROUP (ORDER BY c.CweId) FROM dbo.AdvisoryCwe c WHERE c.AdvisoryID = a.AdvisoryID) AS CweList,
       (SELECT STRING_AGG(d.Name, ',') WITHIN GROUP (ORDER BY d.Name) FROM (
            SELECT DISTINCT p.Name FROM dbo.AdvisoryAffectedVersion aav
            JOIN dbo.PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
            JOIN dbo.Package p ON p.PackageID = pv.PackageID
            WHERE aav.AdvisoryID = a.AdvisoryID) d) AS AffectedPackages,
       (SELECT COUNT(*) FROM dbo.AdvisoryAffectedVersion aav WHERE aav.AdvisoryID = a.AdvisoryID) AS AffectedStoredVersions,
       CONCAT('https://osv.dev/vulnerability/', a.OsvId) AS OsvUrl
FROM dbo.Advisory a
JOIN dbo.Severity sev ON sev.SeverityID = a.SeverityID;
GO

-- ---------------------------------------------------------------------------
-- Central fact (business rule 16)
-- ---------------------------------------------------------------------------

CREATE VIEW gold.fact_exposure AS
SELECT cm.SnapshotID,
       s.SnapshotLabel,
       s.SnapshotKind,
       s.SnapshotDate,
       s.TimelineOrder,
       s.NextSnapshotDate,
       s.NextSnapshotLabel,
       cm.ApplicationID,
       ap.AppName,
       av.AppVersion,
       CONCAT(ap.AppName, '@', COALESCE(av.AppVersion, '?')) AS AppVersionLabel,
       cm.PackageVersionID,
       pv.VersionKey,
       p.Name AS PackageName,
       pv.Version,
       cm.Relation,
       aav.AdvisoryID,
       a.OsvId,
       sev.Name      AS Severity,
       sev.SortOrder AS SeveritySort,
       a.CvssScore,
       CAST(a.PublishedAt AS date)      AS AdvisoryPublishedOn,
       aav.FixedVersion,
       CAST(aav.FixPublishedAt AS date) AS FixPublishedOn,
       CASE WHEN aav.FixPublishedAt IS NOT NULL AND CAST(aav.FixPublishedAt AS date) <= s.SnapshotDate
            THEN 1 ELSE 0 END AS FixAvailableAtSnapshot,
       CASE WHEN aav.FixPublishedAt IS NOT NULL AND CAST(aav.FixPublishedAt AS date) <= s.SnapshotDate
            THEN DATEDIFF(day, CAST(aav.FixPublishedAt AS date), s.SnapshotDate) END AS DaysFixAvailableAtSnapshot,
       CASE WHEN CAST(a.PublishedAt AS date) > s.SnapshotDate THEN 1 ELSE 0 END AS DisclosedAfterSnapshot
FROM dbo.ClosureMember cm
JOIN gold.dim_snapshot s             ON s.SnapshotID = cm.SnapshotID
JOIN dbo.AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID
JOIN dbo.Advisory a                  ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
JOIN dbo.Severity sev                ON sev.SeverityID = a.SeverityID
JOIN dbo.PackageVersion pv           ON pv.PackageVersionID = cm.PackageVersionID
JOIN dbo.Package p                   ON p.PackageID = pv.PackageID
JOIN gold.dim_application ap         ON ap.ApplicationID = cm.ApplicationID
LEFT JOIN gold.app_version av        ON av.SnapshotID = cm.SnapshotID AND av.ApplicationID = cm.ApplicationID;
GO

CREATE VIEW gold.fact_closure_member AS
SELECT cm.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder, s.IsReference,
       cm.ApplicationID, ap.AppName,
       cm.PackageVersionID, pv.VersionKey, pv.PackageID, p.Name AS PackageName, pv.Version,
       cm.Relation, CAST(cm.IsBundled AS int) AS IsBundled,
       CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END AS IsVulnerable
FROM dbo.ClosureMember cm
JOIN gold.dim_snapshot s     ON s.SnapshotID = cm.SnapshotID
JOIN gold.dim_application ap ON ap.ApplicationID = cm.ApplicationID
JOIN dbo.PackageVersion pv   ON pv.PackageVersionID = cm.PackageVersionID
JOIN dbo.Package p           ON p.PackageID = pv.PackageID
LEFT JOIN gold.vulnerable_version vv ON vv.PackageVersionID = cm.PackageVersionID;
GO

CREATE VIEW gold.fact_advisory_fix AS
SELECT aav.AdvisoryID, a.OsvId, sev.Name AS Severity, sev.SortOrder AS SeveritySort, a.CvssScore,
       aav.PackageVersionID, pv.VersionKey, pv.PackageID, p.Name AS PackageName, pv.Version,
       aav.FixedVersion,
       CAST(aav.FixPublishedAt AS date) AS FixPublishedOn,
       CAST(a.PublishedAt AS date)      AS AdvisoryPublishedOn,
       CASE WHEN EXISTS (SELECT 1 FROM dbo.ClosureMember cm JOIN gold.ref_snapshot r ON r.SnapshotID = cm.SnapshotID
                         WHERE cm.PackageVersionID = aav.PackageVersionID) THEN 1 ELSE 0 END AS InReferenceSnapshot
FROM dbo.AdvisoryAffectedVersion aav
JOIN dbo.Advisory a        ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
JOIN dbo.Severity sev      ON sev.SeverityID = a.SeverityID
JOIN dbo.PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
JOIN dbo.Package p         ON p.PackageID = pv.PackageID;
GO

CREATE VIEW gold.bridge_package_maintainer AS
SELECT cm.PackageID, p.Name AS PackageName, cm.MaintainerID, cm.NpmUsername,
       (SELECT COUNT(*) FROM gold.current_maintainer x WHERE x.PackageID = cm.PackageID) AS PackageMaintainerCount
FROM gold.current_maintainer cm
JOIN dbo.Package p ON p.PackageID = cm.PackageID;
GO

CREATE VIEW gold.snapshot_summary AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder, s.IsReference,
       (SELECT COUNT(DISTINCT cm.ApplicationID) FROM dbo.ClosureMember cm WHERE cm.SnapshotID = s.SnapshotID) AS Applications,
       (SELECT COUNT(*) FROM dbo.ClosureMember cm WHERE cm.SnapshotID = s.SnapshotID) AS ClosureMembers,
       (SELECT COUNT(DISTINCT cm.PackageVersionID) FROM dbo.ClosureMember cm WHERE cm.SnapshotID = s.SnapshotID) AS PackageVersions,
       (SELECT COUNT(DISTINCT pv.PackageID) FROM dbo.ClosureMember cm
        JOIN dbo.PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
        WHERE cm.SnapshotID = s.SnapshotID) AS Packages,
       (SELECT COUNT(DISTINCT f.ApplicationID)    FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS ExposedApplications,
       (SELECT COUNT(DISTINCT f.PackageVersionID) FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS VulnerableVersions,
       (SELECT COUNT(DISTINCT f.PackageName)      FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS VulnerablePackages,
       (SELECT COUNT(DISTINCT f.AdvisoryID)       FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS Advisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'CRITICAL') AS CriticalAdvisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'HIGH')     AS HighAdvisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'MODERATE') AS ModerateAdvisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold.fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'LOW')      AS LowAdvisories
FROM gold.dim_snapshot s;
GO

-- ---------------------------------------------------------------------------
-- Report 1: Staleness curve
-- ---------------------------------------------------------------------------

CREATE VIEW gold.staleness_curve AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder,
       CAST(e.AsOfDate AS date) AS CalculatedOn,
       CASE WHEN e.AsOfDate = (SELECT MAX(x.AsOfDate) FROM dbo.ExposureDaily x WHERE x.SnapshotID = e.SnapshotID)
            THEN 1 ELSE 0 END AS IsLatestCalculation,
       e.VulnerablePackages,
       e.VulnerableVersions,
       e.AdvisoryRecords
FROM dbo.ExposureDaily e
JOIN gold.dim_snapshot s ON s.SnapshotID = e.SnapshotID;
GO

-- ---------------------------------------------------------------------------
-- Report 2: Concentration
-- ---------------------------------------------------------------------------

CREATE VIEW gold.concentration_package AS
WITH pkg_app AS (
    SELECT DISTINCT cm.SnapshotID, pv.PackageID, ap.AppName
    FROM dbo.ClosureMember cm
    JOIN dbo.PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
    JOIN gold.dim_application ap ON ap.ApplicationID = cm.ApplicationID
    WHERE cm.Relation <> 'SELF'
),
apps AS (
    SELECT SnapshotID, PackageID, STRING_AGG(AppName, ',') WITHIN GROUP (ORDER BY AppName) AS Applications
    FROM pkg_app GROUP BY SnapshotID, PackageID
),
mc AS (SELECT PackageID, COUNT(*) AS n FROM gold.current_maintainer GROUP BY PackageID)
SELECT x.SnapshotID, x.SnapshotLabel, x.SnapshotKind, x.SnapshotDate, x.IsReference,
       x.PackageID, x.PackageKey, x.PackageName, x.ApplicationCount, apps.Applications,
       x.VersionsInSnapshot, x.MinDepth, x.IsDirectDependency, x.HasVulnerableVersion,
       COALESCE(mc.n, 0) AS CurrentMaintainerCount,
       CASE WHEN x.ApplicationCount >= 10 THEN '10+'
            WHEN x.ApplicationCount >= 5  THEN '5-9'
            WHEN x.ApplicationCount >= 2  THEN '2-4'
            ELSE '1' END AS ApplicationCountBucket
FROM (
    SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.IsReference,
           p.PackageID, p.PackageKey, p.Name AS PackageName,
           COUNT(DISTINCT cm.ApplicationID)    AS ApplicationCount,
           COUNT(DISTINCT cm.PackageVersionID) AS VersionsInSnapshot,
           MIN(gm.MinDepth)                    AS MinDepth,
           MAX(CASE WHEN cm.Relation = 'DIRECT' THEN 1 ELSE 0 END) AS IsDirectDependency,
           MAX(CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END) AS HasVulnerableVersion
    FROM dbo.ClosureMember cm
    JOIN gold.dim_snapshot s      ON s.SnapshotID = cm.SnapshotID
    JOIN dbo.PackageVersion pv    ON pv.PackageVersionID = cm.PackageVersionID
    JOIN dbo.Package p            ON p.PackageID = pv.PackageID
    LEFT JOIN dbo.GraphMetric gm  ON gm.SnapshotID = cm.SnapshotID AND gm.PackageVersionID = cm.PackageVersionID
    LEFT JOIN gold.vulnerable_version vv ON vv.PackageVersionID = cm.PackageVersionID
    WHERE cm.Relation <> 'SELF'
    GROUP BY s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.IsReference,
             p.PackageID, p.PackageKey, p.Name
) x
LEFT JOIN mc   ON mc.PackageID = x.PackageID
LEFT JOIN apps ON apps.SnapshotID = x.SnapshotID AND apps.PackageID = x.PackageID;
GO

CREATE VIEW gold.concentration_version AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.IsReference,
       gm.PackageVersionID, pv.VersionKey, p.Name AS PackageName, pv.Version,
       gm.ApplicationCount, gm.MinDepth,
       COALESCE(vv.ActiveAdvisoryCount, 0) AS ActiveAdvisoryCount,
       CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END AS IsVulnerable,
       (SELECT sev.Name FROM dbo.Severity sev WHERE sev.SortOrder = vv.MaxSeveritySort) AS MaxSeverity,
       gm.ComputedAt
FROM dbo.GraphMetric gm
JOIN gold.dim_snapshot s   ON s.SnapshotID = gm.SnapshotID
JOIN dbo.PackageVersion pv ON pv.PackageVersionID = gm.PackageVersionID
JOIN dbo.Package p         ON p.PackageID = pv.PackageID
LEFT JOIN gold.vulnerable_version vv ON vv.PackageVersionID = gm.PackageVersionID;
GO

-- ---------------------------------------------------------------------------
-- Report 3: Severity over time
-- ---------------------------------------------------------------------------

CREATE VIEW gold.severity_by_snapshot AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder,
       sev.Name AS Severity, sev.SortOrder AS SeveritySort,
       COUNT(DISTINCT f.AdvisoryID)       AS AdvisoryCount,
       COUNT(DISTINCT f.ApplicationID)    AS ExposedApplications,
       COUNT(DISTINCT f.PackageVersionID) AS AffectedVersions
FROM gold.dim_snapshot s
CROSS JOIN dbo.Severity sev
LEFT JOIN gold.fact_exposure f ON f.SnapshotID = s.SnapshotID AND f.Severity = sev.Name
GROUP BY s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder, sev.Name, sev.SortOrder;
GO

-- ---------------------------------------------------------------------------
-- Report 4: Disclosure lead time
-- ---------------------------------------------------------------------------

CREATE VIEW gold.disclosure_lead_time AS
SELECT y.*,
       CASE WHEN y.FixPublishedOn IS NULL THEN 'No fix released'
            WHEN y.LeadTimeDays > 0  THEN 'Fix before advisory'
            WHEN y.LeadTimeDays = 0  THEN 'Same day'
            ELSE 'Fix after advisory' END AS LeadTimeCategory,
       CASE WHEN y.FixPublishedOn IS NULL THEN 'No fix'
            WHEN y.LeadTimeDays < 0    THEN 'Fix after advisory'
            WHEN y.LeadTimeDays = 0    THEN '0 days'
            WHEN y.LeadTimeDays <= 7   THEN '1-7 days'
            WHEN y.LeadTimeDays <= 30  THEN '8-30 days'
            WHEN y.LeadTimeDays <= 180 THEN '31-180 days'
            WHEN y.LeadTimeDays <= 365 THEN '181-365 days'
            ELSE 'Over 1 year' END AS LeadTimeBucket
FROM (
    SELECT a.AdvisoryID, a.OsvId, sev.Name AS Severity, sev.SortOrder AS SeveritySort, a.CvssScore,
           p.PackageID, p.Name AS PackageName, aav.FixedVersion,
           CAST(a.PublishedAt AS date) AS AdvisoryPublishedOn,
           CAST(MIN(aav.FixPublishedAt) AS date) AS FixPublishedOn,
           DATEDIFF(day, CAST(MIN(aav.FixPublishedAt) AS date), CAST(a.PublishedAt AS date)) AS LeadTimeDays,
           COUNT(*) AS AffectedStoredVersions,
           MAX(CASE WHEN r.PackageVersionID IS NULL THEN 0 ELSE 1 END) AS InReferenceSnapshot
    FROM dbo.AdvisoryAffectedVersion aav
    JOIN dbo.Advisory a        ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
    JOIN dbo.Severity sev      ON sev.SeverityID = a.SeverityID
    JOIN dbo.PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
    JOIN dbo.Package p         ON p.PackageID = pv.PackageID
    LEFT JOIN (SELECT DISTINCT cm.PackageVersionID FROM dbo.ClosureMember cm
               JOIN gold.ref_snapshot rs ON rs.SnapshotID = cm.SnapshotID) r
           ON r.PackageVersionID = aav.PackageVersionID
    GROUP BY a.AdvisoryID, a.OsvId, sev.Name, sev.SortOrder, a.CvssScore, a.PublishedAt,
             p.PackageID, p.Name, aav.FixedVersion
) y;
GO

-- ---------------------------------------------------------------------------
-- Report 5: Remediation lag
-- ---------------------------------------------------------------------------

CREATE VIEW gold.remediation_lag AS
WITH tl AS (
    SELECT SnapshotID, SnapshotLabel, SnapshotDate FROM gold.dim_snapshot WHERE SnapshotKind <> 'BASE'
),
pairs AS (
    SELECT f.ApplicationID, f.AppName, f.AdvisoryID, f.OsvId, f.Severity, f.SeveritySort,
           MIN(f.FixedVersion)        AS FixedVersion,
           MIN(f.AdvisoryPublishedOn) AS AdvisoryPublishedOn,
           MIN(f.FixPublishedOn)      AS FixPublishedOn,
           MIN(f.SnapshotDate)        AS FirstExposedDate,
           MAX(f.SnapshotDate)        AS LastExposedDate,
           COUNT(DISTINCT f.SnapshotID) AS SnapshotsExposed
    FROM gold.fact_exposure f
    WHERE f.SnapshotKind <> 'BASE'
    GROUP BY f.ApplicationID, f.AppName, f.AdvisoryID, f.OsvId, f.Severity, f.SeveritySort
),
pkgs AS (
    SELECT ApplicationID, AdvisoryID, STRING_AGG(PackageName, ',') WITHIN GROUP (ORDER BY PackageName) AS Packages
    FROM (SELECT DISTINCT ApplicationID, AdvisoryID, PackageName FROM gold.fact_exposure WHERE SnapshotKind <> 'BASE') d
    GROUP BY ApplicationID, AdvisoryID
),
clk AS (
    SELECT p.*, pk.Packages,
           CASE WHEN p.FixPublishedOn IS NOT NULL AND p.FixPublishedOn > p.AdvisoryPublishedOn
                THEN p.FixPublishedOn ELSE p.AdvisoryPublishedOn END AS ClockStartOn,
           (SELECT MIN(t.SnapshotDate) FROM tl t
            JOIN gold.app_version av ON av.SnapshotID = t.SnapshotID AND av.ApplicationID = p.ApplicationID
            WHERE t.SnapshotDate > p.LastExposedDate) AS FirstClearDate,
           (SELECT MAX(t.SnapshotDate) FROM tl t) AS LatestTimelineDate
    FROM pairs p
    LEFT JOIN pkgs pk ON pk.ApplicationID = p.ApplicationID AND pk.AdvisoryID = p.AdvisoryID
)
SELECT c.ApplicationID, c.AppName, c.AdvisoryID, c.OsvId, c.Severity, c.SeveritySort, c.Packages,
       c.FixedVersion, c.AdvisoryPublishedOn, c.FixPublishedOn, c.ClockStartOn,
       c.FirstExposedDate,
       (SELECT MIN(t.SnapshotLabel) FROM tl t WHERE t.SnapshotDate = c.FirstExposedDate) AS FirstExposedSnapshot,
       c.LastExposedDate,
       (SELECT MIN(t.SnapshotLabel) FROM tl t WHERE t.SnapshotDate = c.LastExposedDate) AS LastExposedSnapshot,
       c.FirstClearDate,
       (SELECT MIN(t.SnapshotLabel) FROM tl t WHERE t.SnapshotDate = c.FirstClearDate) AS FirstClearSnapshot,
       c.SnapshotsExposed,
       CASE WHEN c.FirstClearDate IS NULL THEN 'Still exposed'
            WHEN c.FirstClearDate <= c.ClockStartOn THEN 'Moved on before fix or advisory'
            ELSE 'Remediated' END AS RemediationStatus,
       CASE WHEN c.FirstClearDate > c.ClockStartOn THEN
            CASE WHEN c.LastExposedDate > c.ClockStartOn THEN DATEDIFF(day, c.ClockStartOn, c.LastExposedDate) ELSE 0 END
            END AS LagDaysMin,
       CASE WHEN c.FirstClearDate > c.ClockStartOn THEN DATEDIFF(day, c.ClockStartOn, c.FirstClearDate) END AS LagDaysMax,
       CASE WHEN c.FirstClearDate IS NULL AND c.LatestTimelineDate > c.ClockStartOn THEN
            DATEDIFF(day, c.ClockStartOn, c.LatestTimelineDate) END AS DaysOpenSoFar
FROM clk c;
GO

CREATE VIEW gold.remediation_by_snapshot AS
WITH pair AS (
    SELECT SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder, ApplicationID, AdvisoryID,
           MAX(FixAvailableAtSnapshot)     AS FixAvailable,
           MAX(DaysFixAvailableAtSnapshot) AS DaysFixAvailable,
           MIN(DisclosedAfterSnapshot)     AS DisclosedAfter
    FROM gold.fact_exposure
    GROUP BY SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder, ApplicationID, AdvisoryID
)
SELECT SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder,
       COUNT(*)                                              AS ExposurePairs,
       SUM(FixAvailable)                                     AS PairsWithFixAvailable,
       SUM(CASE WHEN FixAvailable = 0 THEN 1 ELSE 0 END)     AS PairsWithoutFix,
       SUM(DisclosedAfter)                                   AS PairsDisclosedAfterSnapshot,
       ROUND(AVG(CASE WHEN FixAvailable = 1 THEN CAST(DaysFixAvailable AS float) END), 1) AS AvgDaysFixAvailable,
       MAX(DaysFixAvailable)                                 AS MaxDaysFixAvailable
FROM pair
GROUP BY SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder;
GO

-- ---------------------------------------------------------------------------
-- Report 6: Maintainer risk
-- ---------------------------------------------------------------------------

CREATE VIEW gold.maintainer_risk AS
WITH ref AS (SELECT * FROM gold.ref_snapshot),
usage AS (
    SELECT pv.PackageID, COUNT(DISTINCT cm.ApplicationID) AS ApplicationCount
    FROM dbo.ClosureMember cm
    JOIN ref r                 ON r.SnapshotID = cm.SnapshotID
    JOIN dbo.PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
    WHERE cm.Relation <> 'SELF'
    GROUP BY pv.PackageID
),
mc AS (
    SELECT PackageID, COUNT(*) AS MaintainerCount, STRING_AGG(NpmUsername, ', ') WITHIN GROUP (ORDER BY NpmUsername) AS Maintainers
    FROM gold.current_maintainer GROUP BY PackageID
),
rel AS (
    SELECT PackageID, MAX(PublishedAt) AS LastVersionPublishedAt FROM dbo.PackageVersion GROUP BY PackageID
),
apps AS (
    SELECT PackageID, STRING_AGG(AppName, ',') WITHIN GROUP (ORDER BY AppName) AS Applications
    FROM (SELECT DISTINCT pv.PackageID, ap.AppName
          FROM dbo.ClosureMember cm
          JOIN ref r                   ON r.SnapshotID = cm.SnapshotID
          JOIN dbo.PackageVersion pv   ON pv.PackageVersionID = cm.PackageVersionID
          JOIN gold.dim_application ap ON ap.ApplicationID = cm.ApplicationID
          WHERE cm.Relation <> 'SELF') d
    GROUP BY PackageID
),
vul AS (
    SELECT pv.PackageID, SUM(vv.ActiveAdvisoryCount) AS ActiveAdvisoryCount
    FROM gold.vulnerable_version vv JOIN dbo.PackageVersion pv ON pv.PackageVersionID = vv.PackageVersionID
    GROUP BY pv.PackageID
),
base AS (
    SELECT r.SnapshotID, r.Label AS SnapshotLabel, r.AsOfDate AS SnapshotDate,
           p.PackageID, p.PackageKey, p.Name AS PackageName, p.RepositoryUrl,
           u.ApplicationCount,
           apps.Applications,
           COALESCE(mc.MaintainerCount, 0) AS MaintainerCount, mc.Maintainers,
           CAST(COALESCE(p.LastPublishedAt, rel.LastVersionPublishedAt) AS date) AS LastReleaseOn,
           COALESCE(vul.ActiveAdvisoryCount, 0) AS ActiveAdvisoryCount
    FROM usage u
    CROSS JOIN ref r
    JOIN dbo.Package p ON p.PackageID = u.PackageID
    LEFT JOIN mc       ON mc.PackageID = p.PackageID
    LEFT JOIN rel      ON rel.PackageID = p.PackageID
    LEFT JOIN vul      ON vul.PackageID = p.PackageID
    LEFT JOIN apps     ON apps.PackageID = p.PackageID
)
SELECT b.*,
       ROUND(DATEDIFF(day, b.LastReleaseOn, b.SnapshotDate) / 30.4375, 1) AS MonthsSinceLastRelease,
       CASE WHEN b.MaintainerCount = 1 THEN 1 ELSE 0 END AS IsSingleMaintainer,
       CASE WHEN DATEDIFF(day, b.LastReleaseOn, b.SnapshotDate) >= 731 THEN 1 ELSE 0 END AS IsNoRelease24m,
       CASE WHEN b.ApplicationCount >= 5 THEN 1 ELSE 0 END AS IsWidelyUsed,
       CASE WHEN b.MaintainerCount = 0 THEN 'No maintainer data'
            WHEN b.MaintainerCount = 1 AND DATEDIFF(day, b.LastReleaseOn, b.SnapshotDate) >= 731
                 THEN 'Single maintainer and no release in 24 months'
            WHEN b.MaintainerCount = 1 THEN 'Single maintainer'
            WHEN DATEDIFF(day, b.LastReleaseOn, b.SnapshotDate) >= 731 THEN 'No release in 24 months'
            ELSE 'No flag' END AS RiskCategory
FROM base b;
GO

CREATE VIEW gold.maintainer_reach AS
WITH ref AS (SELECT * FROM gold.ref_snapshot),
pkg_app AS (
    SELECT DISTINCT pv.PackageID, cm.ApplicationID
    FROM dbo.ClosureMember cm
    JOIN ref r                 ON r.SnapshotID = cm.SnapshotID
    JOIN dbo.PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
    WHERE cm.Relation <> 'SELF'
),
mc AS (SELECT PackageID, COUNT(*) AS n FROM gold.current_maintainer GROUP BY PackageID)
SELECT r.Label AS SnapshotLabel,
       m.MaintainerID, m.NpmUsername,
       COUNT(DISTINCT CASE WHEN pa.PackageID IS NOT NULL THEN cm.PackageID END) AS PackagesInSnapshot,
       COUNT(DISTINCT CASE WHEN pa.PackageID IS NOT NULL AND mc.n = 1 THEN cm.PackageID END) AS SoleMaintainerPackages,
       COUNT(DISTINCT pa.ApplicationID) AS ApplicationsReached,
       COUNT(DISTINCT CASE WHEN mc.n = 1 THEN pa.ApplicationID END) AS ApplicationsReachedAsSoleMaintainer
FROM gold.current_maintainer cm
CROSS JOIN ref r
JOIN dbo.Maintainer m ON m.MaintainerID = cm.MaintainerID
JOIN mc               ON mc.PackageID = cm.PackageID
LEFT JOIN pkg_app pa  ON pa.PackageID = cm.PackageID
GROUP BY r.Label, m.MaintainerID, m.NpmUsername
HAVING COUNT(DISTINCT pa.ApplicationID) > 0;
GO

-- ---------------------------------------------------------------------------
-- Report 7: New alerts
-- ---------------------------------------------------------------------------

CREATE VIEW gold.alerts AS
SELECT al.AlertID,
       al.Status,
       CASE al.Status WHEN 'NEW' THEN 1 WHEN 'ACK' THEN 2 WHEN 'RESOLVED' THEN 3 WHEN 'WITHDRAWN' THEN 4 ELSE 5 END AS StatusSort,
       CASE WHEN al.Status IN ('NEW', 'ACK') THEN 1 ELSE 0 END AS IsOpen,
       al.CreatedAt,
       CAST(al.CreatedAt AS date) AS CreatedOn,
       DATEDIFF(second, al.CreatedAt, SYSUTCDATETIME()) / 86400 AS DaysSinceCreated,
       al.SnapshotID,
       s.Label AS WeekLabel,
       CASE WHEN al.SnapshotID = (SELECT SnapshotID FROM gold.ref_snapshot) THEN 1 ELSE 0 END AS IsCurrentWeek,
       al.ApplicationID, ap.AppName, av.AppVersion,
       CONCAT(ap.AppName, '@', COALESCE(av.AppVersion, '?')) AS AppVersionLabel,
       al.PackageVersionID, pv.VersionKey, p.Name AS PackageName, pv.Version,
       al.AdvisoryID, a.OsvId, a.Summary, sev.Name AS Severity, sev.SortOrder AS SeveritySort, a.CvssScore,
       aav.FixedVersion,
       al.DependencyPath,
       CONCAT('https://osv.dev/vulnerability/', a.OsvId) AS OsvUrl
FROM dbo.Alert al
JOIN dbo.Snapshot s          ON s.SnapshotID = al.SnapshotID
JOIN gold.dim_application ap ON ap.ApplicationID = al.ApplicationID
JOIN dbo.PackageVersion pv   ON pv.PackageVersionID = al.PackageVersionID
JOIN dbo.Package p           ON p.PackageID = pv.PackageID
JOIN dbo.Advisory a          ON a.AdvisoryID = al.AdvisoryID
JOIN dbo.Severity sev        ON sev.SeverityID = a.SeverityID
LEFT JOIN dbo.AdvisoryAffectedVersion aav ON aav.AdvisoryID = al.AdvisoryID AND aav.PackageVersionID = al.PackageVersionID
LEFT JOIN gold.app_version av ON av.SnapshotID = al.SnapshotID AND av.ApplicationID = al.ApplicationID;
GO
