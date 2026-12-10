-- Gold layer for Tableau: SQLite dialect.
--
-- These views sit on top of the Silver tables (the 19 ERD tables) and hold no
-- data of their own. build_extracts.py creates them as TEMP views on a copy of
-- the source database, so the chatbot's database is never modified.
-- sql/gold_views_tsql.sql is the same layer for Azure SQL (schema gold).
--
-- Conventions
--   * Reports read only snapshots with IsLive = 1 (business rule 10).
--   * Exposure counts only advisories with WithdrawnAt IS NULL (rule 15).
--   * Every view repeats the human-readable labels (AppName, SnapshotLabel,
--     OsvId ...) next to the IDs, so each extract works on its own in Tableau.
--   * Dates are ISO 'YYYY-MM-DD' text; day differences use julianday().

-- ---------------------------------------------------------------------------
-- Helpers
-- ---------------------------------------------------------------------------

-- The snapshot that "current state" views (maintainer risk, alerts) use:
-- the newest live weekly snapshot, or CUR when no week is live yet.
CREATE VIEW gold_ref_snapshot AS
SELECT SnapshotID, Label, date(AsOfDate) AS AsOfDate
FROM (
    SELECT SnapshotID, Label, AsOfDate,
           ROW_NUMBER() OVER (
               ORDER BY CASE WHEN Label LIKE 'W%' THEN 0 WHEN Label = 'CUR' THEN 1 ELSE 2 END,
                        AsOfDate DESC) AS rn
    FROM Snapshot
    WHERE IsLive = 1 AND Label <> 'BASE'
)
WHERE rn = 1;

-- Each application's own root version in each snapshot (its SELF member).
CREATE VIEW gold_app_version AS
SELECT cm.SnapshotID, cm.ApplicationID, pv.Version AS AppVersion
FROM ClosureMember cm
JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
WHERE cm.Relation = 'SELF';

-- Current maintainers: the pairs seen in the package's latest npm document.
CREATE VIEW gold_current_maintainer AS
SELECT pm.PackageID, pm.MaintainerID, m.NpmUsername
FROM PackageMaintainer pm
JOIN Maintainer m ON m.MaintainerID = pm.MaintainerID
WHERE COALESCE(pm.LastSeenOn, '') = (
    SELECT COALESCE(MAX(x.LastSeenOn), '') FROM PackageMaintainer x WHERE x.PackageID = pm.PackageID);

-- Versions with at least one active (not withdrawn) advisory.
CREATE VIEW gold_vulnerable_version AS
SELECT aav.PackageVersionID,
       COUNT(*)           AS ActiveAdvisoryCount,
       MAX(sev.SortOrder) AS MaxSeveritySort
FROM AdvisoryAffectedVersion aav
JOIN Advisory a   ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
JOIN Severity sev ON sev.SeverityID = a.SeverityID
GROUP BY aav.PackageVersionID;

-- ---------------------------------------------------------------------------
-- Dimensions
-- ---------------------------------------------------------------------------

CREATE VIEW gold_dim_snapshot AS
SELECT s.SnapshotID,
       s.Label AS SnapshotLabel,
       s.SnapshotType,
       CASE WHEN s.Label = 'BASE' THEN 'BASE'
            WHEN s.Label LIKE 'W%' THEN 'WEEKLY'
            ELSE 'DATED' END AS SnapshotKind,
       date(s.AsOfDate) AS SnapshotDate,
       -- 0 for BASE; 1..n in date order for the dated and weekly timeline.
       CASE WHEN s.Label = 'BASE' THEN 0
            ELSE ROW_NUMBER() OVER (PARTITION BY CASE WHEN s.Label = 'BASE' THEN 1 ELSE 0 END
                                    ORDER BY s.AsOfDate) END AS TimelineOrder,
       -- The next snapshot on the timeline (NULL for BASE and for the newest one).
       CASE WHEN s.Label <> 'BASE' THEN date(LEAD(s.AsOfDate) OVER (
            PARTITION BY CASE WHEN s.Label = 'BASE' THEN 1 ELSE 0 END ORDER BY s.AsOfDate)) END AS NextSnapshotDate,
       CASE WHEN s.Label <> 'BASE' THEN LEAD(s.Label) OVER (
            PARTITION BY CASE WHEN s.Label = 'BASE' THEN 1 ELSE 0 END ORDER BY s.AsOfDate) END AS NextSnapshotLabel,
       s.IsFrozen,
       s.IsLive,
       CASE WHEN s.SnapshotID = (SELECT SnapshotID FROM gold_ref_snapshot) THEN 1 ELSE 0 END AS IsReference
FROM Snapshot s
WHERE s.IsLive = 1;

CREATE VIEW gold_dim_application AS
SELECT a.ApplicationID,
       p.Name       AS AppName,
       p.PackageKey AS AppPackageKey,
       a.Category,
       (SELECT av.AppVersion FROM gold_app_version av
        JOIN Snapshot s ON s.SnapshotID = av.SnapshotID AND s.Label = 'BASE'
        WHERE av.ApplicationID = a.ApplicationID) AS BaseVersion,
       a.RemovedAt,
       CASE WHEN a.RemovedAt IS NULL THEN 1 ELSE 0 END AS IsActive
FROM Application a
JOIN Package p ON p.PackageID = a.PackageID;

CREATE VIEW gold_dim_package AS
SELECT p.PackageID,
       p.PackageKey,
       p.Name AS PackageName,
       CASE WHEN p.Name LIKE '@%' THEN 1 ELSE 0 END AS IsScoped,
       p.Description,
       p.RepositoryUrl,
       date(p.FirstPublishedAt) AS FirstPublishedOn,
       date(p.LastPublishedAt)  AS LastPublishedOn,
       -- Last release: the registry's last publish time, else the newest stored version.
       date(COALESCE(p.LastPublishedAt,
                     (SELECT MAX(pv.PublishedAt) FROM PackageVersion pv WHERE pv.PackageID = p.PackageID))) AS LastReleaseOn,
       CASE WHEN EXISTS (SELECT 1 FROM Application a WHERE a.PackageID = p.PackageID) THEN 1 ELSE 0 END AS IsApplication,
       (SELECT COUNT(*) FROM gold_current_maintainer cm WHERE cm.PackageID = p.PackageID) AS CurrentMaintainerCount,
       'https://www.npmjs.com/package/' || p.Name AS NpmUrl
FROM Package p;

CREATE VIEW gold_dim_package_version AS
SELECT pv.PackageVersionID,
       pv.VersionKey,
       pv.PackageID,
       p.Name AS PackageName,
       pv.Version,
       date(pv.PublishedAt) AS PublishedOn,
       pv.IsDeprecated,
       l.SpdxExpression AS License,
       COALESCE(vv.ActiveAdvisoryCount, 0) AS ActiveAdvisoryCount,
       CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END AS IsVulnerable
FROM PackageVersion pv
JOIN Package p ON p.PackageID = pv.PackageID
LEFT JOIN License l ON l.LicenseID = pv.LicenseID
LEFT JOIN gold_vulnerable_version vv ON vv.PackageVersionID = pv.PackageVersionID;

CREATE VIEW gold_dim_advisory AS
SELECT a.AdvisoryID,
       a.OsvId,
       a.RecordType,
       a.Summary,
       sev.Name      AS Severity,
       sev.SortOrder AS SeveritySort,
       a.CvssScore,
       a.CvssVector,
       date(a.PublishedAt) AS PublishedOn,
       date(a.ModifiedAt)  AS ModifiedOn,
       date(a.WithdrawnAt) AS WithdrawnOn,
       CASE WHEN a.WithdrawnAt IS NULL THEN 0 ELSE 1 END AS IsWithdrawn,
       (SELECT GROUP_CONCAT(c.CweId, ', ') FROM AdvisoryCwe c WHERE c.AdvisoryID = a.AdvisoryID) AS CweList,
       (SELECT GROUP_CONCAT(DISTINCT p.Name) FROM AdvisoryAffectedVersion aav
        JOIN PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
        JOIN Package p ON p.PackageID = pv.PackageID
        WHERE aav.AdvisoryID = a.AdvisoryID) AS AffectedPackages,
       (SELECT COUNT(*) FROM AdvisoryAffectedVersion aav WHERE aav.AdvisoryID = a.AdvisoryID) AS AffectedStoredVersions,
       'https://osv.dev/vulnerability/' || a.OsvId AS OsvUrl
FROM Advisory a
JOIN Severity sev ON sev.SeverityID = a.SeverityID;

-- ---------------------------------------------------------------------------
-- Central fact: one row per live snapshot x application x affected version x
-- active advisory. This is business rule 16 ("an application is exposed ...").
-- ---------------------------------------------------------------------------

CREATE VIEW gold_fact_exposure AS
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
       ap.AppName || '@' || COALESCE(av.AppVersion, '?') AS AppVersionLabel,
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
       date(a.PublishedAt)      AS AdvisoryPublishedOn,
       aav.FixedVersion,
       date(aav.FixPublishedAt) AS FixPublishedOn,
       CASE WHEN aav.FixPublishedAt IS NOT NULL AND date(aav.FixPublishedAt) <= s.SnapshotDate
            THEN 1 ELSE 0 END AS FixAvailableAtSnapshot,
       CASE WHEN aav.FixPublishedAt IS NOT NULL AND date(aav.FixPublishedAt) <= s.SnapshotDate
            THEN CAST(julianday(s.SnapshotDate) - julianday(date(aav.FixPublishedAt)) AS INTEGER) END
            AS DaysFixAvailableAtSnapshot,
       -- 1 when the version was already installed before anyone knew it was vulnerable.
       CASE WHEN date(a.PublishedAt) > s.SnapshotDate THEN 1 ELSE 0 END AS DisclosedAfterSnapshot
FROM ClosureMember cm
JOIN gold_dim_snapshot s         ON s.SnapshotID = cm.SnapshotID
JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID
JOIN Advisory a                  ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
JOIN Severity sev                ON sev.SeverityID = a.SeverityID
JOIN PackageVersion pv           ON pv.PackageVersionID = cm.PackageVersionID
JOIN Package p                   ON p.PackageID = pv.PackageID
JOIN gold_dim_application ap     ON ap.ApplicationID = cm.ApplicationID
LEFT JOIN gold_app_version av    ON av.SnapshotID = cm.SnapshotID AND av.ApplicationID = cm.ApplicationID;

-- Closure membership with labels: one row per live snapshot x application x
-- installed version (SELF, DIRECT or INDIRECT).
CREATE VIEW gold_fact_closure_member AS
SELECT cm.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder, s.IsReference,
       cm.ApplicationID, ap.AppName,
       cm.PackageVersionID, pv.VersionKey, pv.PackageID, p.Name AS PackageName, pv.Version,
       cm.Relation, cm.IsBundled,
       CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END AS IsVulnerable
FROM ClosureMember cm
JOIN gold_dim_snapshot s     ON s.SnapshotID = cm.SnapshotID
JOIN gold_dim_application ap ON ap.ApplicationID = cm.ApplicationID
JOIN PackageVersion pv       ON pv.PackageVersionID = cm.PackageVersionID
JOIN Package p               ON p.PackageID = pv.PackageID
LEFT JOIN gold_vulnerable_version vv ON vv.PackageVersionID = cm.PackageVersionID;

-- Affected versions of active advisories, with the fix: one row per
-- advisory x affected stored version.
CREATE VIEW gold_fact_advisory_fix AS
SELECT aav.AdvisoryID, a.OsvId, sev.Name AS Severity, sev.SortOrder AS SeveritySort, a.CvssScore,
       aav.PackageVersionID, pv.VersionKey, pv.PackageID, p.Name AS PackageName, pv.Version,
       aav.FixedVersion,
       date(aav.FixPublishedAt) AS FixPublishedOn,
       date(a.PublishedAt)      AS AdvisoryPublishedOn,
       CASE WHEN EXISTS (SELECT 1 FROM ClosureMember cm JOIN gold_ref_snapshot r ON r.SnapshotID = cm.SnapshotID
                         WHERE cm.PackageVersionID = aav.PackageVersionID) THEN 1 ELSE 0 END AS InReferenceSnapshot
FROM AdvisoryAffectedVersion aav
JOIN Advisory a        ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
JOIN Severity sev      ON sev.SeverityID = a.SeverityID
JOIN PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
JOIN Package p         ON p.PackageID = pv.PackageID;

-- Current maintainer of each package (many-to-many bridge).
CREATE VIEW gold_bridge_package_maintainer AS
SELECT cm.PackageID, p.Name AS PackageName, cm.MaintainerID, cm.NpmUsername,
       (SELECT COUNT(*) FROM gold_current_maintainer x WHERE x.PackageID = cm.PackageID) AS PackageMaintainerCount
FROM gold_current_maintainer cm
JOIN Package p ON p.PackageID = cm.PackageID;

-- KPI tiles: one row per live snapshot, computed from the current data.
CREATE VIEW gold_snapshot_summary AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder, s.IsReference,
       (SELECT COUNT(DISTINCT cm.ApplicationID) FROM ClosureMember cm WHERE cm.SnapshotID = s.SnapshotID) AS Applications,
       (SELECT COUNT(*) FROM ClosureMember cm WHERE cm.SnapshotID = s.SnapshotID) AS ClosureMembers,
       (SELECT COUNT(DISTINCT cm.PackageVersionID) FROM ClosureMember cm WHERE cm.SnapshotID = s.SnapshotID) AS PackageVersions,
       (SELECT COUNT(DISTINCT pv.PackageID) FROM ClosureMember cm
        JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
        WHERE cm.SnapshotID = s.SnapshotID) AS Packages,
       (SELECT COUNT(DISTINCT f.ApplicationID)    FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS ExposedApplications,
       (SELECT COUNT(DISTINCT f.PackageVersionID) FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS VulnerableVersions,
       (SELECT COUNT(DISTINCT f.PackageName)      FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS VulnerablePackages,
       (SELECT COUNT(DISTINCT f.AdvisoryID)       FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID) AS Advisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'CRITICAL') AS CriticalAdvisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'HIGH')     AS HighAdvisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'MODERATE') AS ModerateAdvisories,
       (SELECT COUNT(DISTINCT f.AdvisoryID) FROM gold_fact_exposure f WHERE f.SnapshotID = s.SnapshotID AND f.Severity = 'LOW')      AS LowAdvisories
FROM gold_dim_snapshot s;

-- ---------------------------------------------------------------------------
-- Report 1: Staleness curve (F3). Straight from ExposureDaily.
-- ---------------------------------------------------------------------------

CREATE VIEW gold_staleness_curve AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder,
       date(e.AsOfDate) AS CalculatedOn,
       CASE WHEN e.AsOfDate = (SELECT MAX(x.AsOfDate) FROM ExposureDaily x WHERE x.SnapshotID = e.SnapshotID)
            THEN 1 ELSE 0 END AS IsLatestCalculation,
       e.VulnerablePackages,
       e.VulnerableVersions,
       e.AdvisoryRecords
FROM ExposureDaily e
JOIN gold_dim_snapshot s ON s.SnapshotID = e.SnapshotID;

-- ---------------------------------------------------------------------------
-- Report 2: Concentration (F4). How many of the 20 applications sit above a
-- package. The application's own root (SELF) does not count.
-- ---------------------------------------------------------------------------

CREATE VIEW gold_concentration_package AS
SELECT x.*,
       CASE WHEN x.ApplicationCount >= 10 THEN '10+'
            WHEN x.ApplicationCount >= 5  THEN '5-9'
            WHEN x.ApplicationCount >= 2  THEN '2-4'
            ELSE '1' END AS ApplicationCountBucket
FROM (
    SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.IsReference,
           p.PackageID, p.PackageKey, p.Name AS PackageName,
           COUNT(DISTINCT cm.ApplicationID)    AS ApplicationCount,
           GROUP_CONCAT(DISTINCT ap.AppName)   AS Applications,
           COUNT(DISTINCT cm.PackageVersionID) AS VersionsInSnapshot,
           MIN(gm.MinDepth)                    AS MinDepth,
           MAX(CASE WHEN cm.Relation = 'DIRECT' THEN 1 ELSE 0 END) AS IsDirectDependency,
           MAX(CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END) AS HasVulnerableVersion,
           (SELECT COUNT(*) FROM gold_current_maintainer m WHERE m.PackageID = p.PackageID) AS CurrentMaintainerCount
    FROM ClosureMember cm
    JOIN gold_dim_snapshot s      ON s.SnapshotID = cm.SnapshotID
    JOIN PackageVersion pv        ON pv.PackageVersionID = cm.PackageVersionID
    JOIN Package p                ON p.PackageID = pv.PackageID
    JOIN gold_dim_application ap  ON ap.ApplicationID = cm.ApplicationID
    LEFT JOIN GraphMetric gm      ON gm.SnapshotID = cm.SnapshotID AND gm.PackageVersionID = cm.PackageVersionID
    LEFT JOIN gold_vulnerable_version vv ON vv.PackageVersionID = cm.PackageVersionID
    WHERE cm.Relation <> 'SELF'
    GROUP BY s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.IsReference,
             p.PackageID, p.PackageKey, p.Name
) x;

-- Version-level figures as the graph computed them (GraphMetric).
CREATE VIEW gold_concentration_version AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.IsReference,
       gm.PackageVersionID, pv.VersionKey, p.Name AS PackageName, pv.Version,
       gm.ApplicationCount, gm.MinDepth,
       COALESCE(vv.ActiveAdvisoryCount, 0) AS ActiveAdvisoryCount,
       CASE WHEN vv.PackageVersionID IS NULL THEN 0 ELSE 1 END AS IsVulnerable,
       (SELECT sev.Name FROM Severity sev WHERE sev.SortOrder = vv.MaxSeveritySort) AS MaxSeverity,
       datetime(gm.ComputedAt) AS ComputedAt
FROM GraphMetric gm
JOIN gold_dim_snapshot s ON s.SnapshotID = gm.SnapshotID
JOIN PackageVersion pv   ON pv.PackageVersionID = gm.PackageVersionID
JOIN Package p           ON p.PackageID = pv.PackageID
LEFT JOIN gold_vulnerable_version vv ON vv.PackageVersionID = gm.PackageVersionID;

-- ---------------------------------------------------------------------------
-- Report 3: Severity over time. Distinct active advisories per snapshot and
-- severity; the cross join keeps zero rows so bars line up.
-- ---------------------------------------------------------------------------

CREATE VIEW gold_severity_by_snapshot AS
SELECT s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder,
       sev.Name AS Severity, sev.SortOrder AS SeveritySort,
       COUNT(DISTINCT f.AdvisoryID)       AS AdvisoryCount,
       COUNT(DISTINCT f.ApplicationID)    AS ExposedApplications,
       COUNT(DISTINCT f.PackageVersionID) AS AffectedVersions
FROM gold_dim_snapshot s
CROSS JOIN Severity sev
LEFT JOIN gold_fact_exposure f ON f.SnapshotID = s.SnapshotID AND f.Severity = sev.Name
GROUP BY s.SnapshotID, s.SnapshotLabel, s.SnapshotKind, s.SnapshotDate, s.TimelineOrder, sev.Name, sev.SortOrder;

-- ---------------------------------------------------------------------------
-- Report 4: Disclosure lead time (F5). One row per advisory x package x fixed
-- version. LeadTimeDays > 0 means the fix was out before the advisory.
-- ---------------------------------------------------------------------------

CREATE VIEW gold_disclosure_lead_time AS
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
           date(a.PublishedAt) AS AdvisoryPublishedOn,
           date(MIN(aav.FixPublishedAt)) AS FixPublishedOn,
           CAST(julianday(date(a.PublishedAt)) - julianday(date(MIN(aav.FixPublishedAt))) AS INTEGER) AS LeadTimeDays,
           COUNT(*) AS AffectedStoredVersions,
           MAX(CASE WHEN EXISTS (SELECT 1 FROM ClosureMember cm JOIN gold_ref_snapshot r ON r.SnapshotID = cm.SnapshotID
                                 WHERE cm.PackageVersionID = aav.PackageVersionID)
                    THEN 1 ELSE 0 END) AS InReferenceSnapshot
    FROM AdvisoryAffectedVersion aav
    JOIN Advisory a        ON a.AdvisoryID = aav.AdvisoryID AND a.WithdrawnAt IS NULL
    JOIN Severity sev      ON sev.SeverityID = a.SeverityID
    JOIN PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
    JOIN Package p         ON p.PackageID = pv.PackageID
    GROUP BY a.AdvisoryID, a.OsvId, sev.Name, sev.SortOrder, a.CvssScore, a.PublishedAt,
             p.PackageID, p.Name, aav.FixedVersion
) y;

-- ---------------------------------------------------------------------------
-- Report 5: Remediation lag (F5). One row per application x advisory that
-- was ever exposed on the dated/weekly timeline (BASE is pinned, so it is
-- left out). The clock starts when the advisory is out AND a fix exists.
-- Snapshots are months apart, so the lag is a range: LagDaysMin..LagDaysMax.
-- ---------------------------------------------------------------------------

CREATE VIEW gold_remediation_lag AS
WITH tl AS (
    SELECT SnapshotID, SnapshotLabel, SnapshotDate FROM gold_dim_snapshot WHERE SnapshotKind <> 'BASE'
),
pairs AS (
    SELECT f.ApplicationID, f.AppName, f.AdvisoryID, f.OsvId, f.Severity, f.SeveritySort,
           GROUP_CONCAT(DISTINCT f.PackageName) AS Packages,
           MIN(f.FixedVersion)        AS FixedVersion,
           MIN(f.AdvisoryPublishedOn) AS AdvisoryPublishedOn,
           MIN(f.FixPublishedOn)      AS FixPublishedOn,
           MIN(f.SnapshotDate)        AS FirstExposedDate,
           MAX(f.SnapshotDate)        AS LastExposedDate,
           COUNT(DISTINCT f.SnapshotID) AS SnapshotsExposed
    FROM gold_fact_exposure f
    WHERE f.SnapshotKind <> 'BASE'
    GROUP BY f.ApplicationID, f.AppName, f.AdvisoryID, f.OsvId, f.Severity, f.SeveritySort
),
clk AS (
    SELECT p.*,
           CASE WHEN p.FixPublishedOn IS NOT NULL AND p.FixPublishedOn > p.AdvisoryPublishedOn
                THEN p.FixPublishedOn ELSE p.AdvisoryPublishedOn END AS ClockStartOn,
           (SELECT MIN(t.SnapshotDate) FROM tl t
            JOIN gold_app_version av ON av.SnapshotID = t.SnapshotID AND av.ApplicationID = p.ApplicationID
            WHERE t.SnapshotDate > p.LastExposedDate) AS FirstClearDate,
           (SELECT MAX(t.SnapshotDate) FROM tl t) AS LatestTimelineDate
    FROM pairs p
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
            CAST(MAX(0, julianday(c.LastExposedDate) - julianday(c.ClockStartOn)) AS INTEGER) END AS LagDaysMin,
       CASE WHEN c.FirstClearDate > c.ClockStartOn THEN
            CAST(julianday(c.FirstClearDate) - julianday(c.ClockStartOn) AS INTEGER) END AS LagDaysMax,
       CASE WHEN c.FirstClearDate IS NULL AND c.LatestTimelineDate > c.ClockStartOn THEN
            CAST(julianday(c.LatestTimelineDate) - julianday(c.ClockStartOn) AS INTEGER) END AS DaysOpenSoFar
FROM clk c;

-- Remediation compared across snapshots: per snapshot, how many exposures
-- already had a fix published, and for how long.
CREATE VIEW gold_remediation_by_snapshot AS
WITH pair AS (
    SELECT SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder, ApplicationID, AdvisoryID,
           MAX(FixAvailableAtSnapshot)     AS FixAvailable,
           MAX(DaysFixAvailableAtSnapshot) AS DaysFixAvailable,
           MIN(DisclosedAfterSnapshot)     AS DisclosedAfter
    FROM gold_fact_exposure
    GROUP BY SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder, ApplicationID, AdvisoryID
)
SELECT SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder,
       COUNT(*)                                              AS ExposurePairs,
       SUM(FixAvailable)                                     AS PairsWithFixAvailable,
       SUM(CASE WHEN FixAvailable = 0 THEN 1 ELSE 0 END)     AS PairsWithoutFix,
       SUM(DisclosedAfter)                                   AS PairsDisclosedAfterSnapshot,
       ROUND(AVG(CASE WHEN FixAvailable = 1 THEN DaysFixAvailable END), 1) AS AvgDaysFixAvailable,
       MAX(DaysFixAvailable)                                 AS MaxDaysFixAvailable
FROM pair
GROUP BY SnapshotID, SnapshotLabel, SnapshotKind, SnapshotDate, TimelineOrder;

-- ---------------------------------------------------------------------------
-- Report 6: Maintainer risk (F4), on the reference snapshot.
-- ---------------------------------------------------------------------------

CREATE VIEW gold_maintainer_risk AS
WITH ref AS (SELECT * FROM gold_ref_snapshot),
usage AS (
    SELECT pv.PackageID,
           COUNT(DISTINCT cm.ApplicationID)  AS ApplicationCount,
           GROUP_CONCAT(DISTINCT ap.AppName) AS Applications
    FROM ClosureMember cm
    JOIN ref r                   ON r.SnapshotID = cm.SnapshotID
    JOIN PackageVersion pv       ON pv.PackageVersionID = cm.PackageVersionID
    JOIN gold_dim_application ap ON ap.ApplicationID = cm.ApplicationID
    WHERE cm.Relation <> 'SELF'
    GROUP BY pv.PackageID
),
mc AS (
    SELECT PackageID, COUNT(*) AS MaintainerCount, GROUP_CONCAT(NpmUsername, ', ') AS Maintainers
    FROM gold_current_maintainer GROUP BY PackageID
),
rel AS (
    SELECT PackageID, MAX(PublishedAt) AS LastVersionPublishedAt FROM PackageVersion GROUP BY PackageID
),
vul AS (
    SELECT pv.PackageID, SUM(vv.ActiveAdvisoryCount) AS ActiveAdvisoryCount
    FROM gold_vulnerable_version vv JOIN PackageVersion pv ON pv.PackageVersionID = vv.PackageVersionID
    GROUP BY pv.PackageID
),
base AS (
    SELECT r.SnapshotID, r.Label AS SnapshotLabel, r.AsOfDate AS SnapshotDate,
           p.PackageID, p.PackageKey, p.Name AS PackageName, p.RepositoryUrl,
           u.ApplicationCount, u.Applications,
           COALESCE(mc.MaintainerCount, 0) AS MaintainerCount, mc.Maintainers,
           date(COALESCE(p.LastPublishedAt, rel.LastVersionPublishedAt)) AS LastReleaseOn,
           COALESCE(vul.ActiveAdvisoryCount, 0) AS ActiveAdvisoryCount
    FROM usage u
    CROSS JOIN ref r
    JOIN Package p   ON p.PackageID = u.PackageID
    LEFT JOIN mc     ON mc.PackageID = p.PackageID
    LEFT JOIN rel    ON rel.PackageID = p.PackageID
    LEFT JOIN vul    ON vul.PackageID = p.PackageID
)
SELECT b.*,
       ROUND((julianday(b.SnapshotDate) - julianday(b.LastReleaseOn)) / 30.4375, 1) AS MonthsSinceLastRelease,
       CASE WHEN b.MaintainerCount = 1 THEN 1 ELSE 0 END AS IsSingleMaintainer,
       CASE WHEN julianday(b.SnapshotDate) - julianday(b.LastReleaseOn) >= 730.5 THEN 1 ELSE 0 END AS IsNoRelease24m,
       CASE WHEN b.ApplicationCount >= 5 THEN 1 ELSE 0 END AS IsWidelyUsed,
       CASE WHEN b.MaintainerCount = 0 THEN 'No maintainer data'
            WHEN b.MaintainerCount = 1 AND julianday(b.SnapshotDate) - julianday(b.LastReleaseOn) >= 730.5
                 THEN 'Single maintainer and no release in 24 months'
            WHEN b.MaintainerCount = 1 THEN 'Single maintainer'
            WHEN julianday(b.SnapshotDate) - julianday(b.LastReleaseOn) >= 730.5 THEN 'No release in 24 months'
            ELSE 'No flag' END AS RiskCategory
FROM base b;

-- "Which applications would break if this one maintainer disappeared?"
CREATE VIEW gold_maintainer_reach AS
WITH ref AS (SELECT * FROM gold_ref_snapshot),
pkg_app AS (
    SELECT DISTINCT pv.PackageID, cm.ApplicationID
    FROM ClosureMember cm
    JOIN ref r             ON r.SnapshotID = cm.SnapshotID
    JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
    WHERE cm.Relation <> 'SELF'
),
mc AS (SELECT PackageID, COUNT(*) AS n FROM gold_current_maintainer GROUP BY PackageID)
SELECT (SELECT Label FROM ref) AS SnapshotLabel,
       m.MaintainerID, m.NpmUsername,
       COUNT(DISTINCT CASE WHEN pa.PackageID IS NOT NULL THEN cm.PackageID END) AS PackagesInSnapshot,
       COUNT(DISTINCT CASE WHEN pa.PackageID IS NOT NULL AND mc.n = 1 THEN cm.PackageID END) AS SoleMaintainerPackages,
       COUNT(DISTINCT pa.ApplicationID) AS ApplicationsReached,
       COUNT(DISTINCT CASE WHEN mc.n = 1 THEN pa.ApplicationID END) AS ApplicationsReachedAsSoleMaintainer
FROM gold_current_maintainer cm
JOIN Maintainer m ON m.MaintainerID = cm.MaintainerID
JOIN mc           ON mc.PackageID = cm.PackageID
LEFT JOIN pkg_app pa ON pa.PackageID = cm.PackageID
GROUP BY m.MaintainerID, m.NpmUsername
HAVING COUNT(DISTINCT pa.ApplicationID) > 0;

-- ---------------------------------------------------------------------------
-- Report 7: New alerts (F7).
-- ---------------------------------------------------------------------------

CREATE VIEW gold_alerts AS
SELECT al.AlertID,
       al.Status,
       CASE al.Status WHEN 'NEW' THEN 1 WHEN 'ACK' THEN 2 WHEN 'RESOLVED' THEN 3 WHEN 'WITHDRAWN' THEN 4 ELSE 5 END AS StatusSort,
       CASE WHEN al.Status IN ('NEW', 'ACK') THEN 1 ELSE 0 END AS IsOpen,
       datetime(al.CreatedAt) AS CreatedAt,
       date(al.CreatedAt)     AS CreatedOn,
       CAST(julianday('now') - julianday(al.CreatedAt) AS INTEGER) AS DaysSinceCreated,
       al.SnapshotID,
       s.Label AS WeekLabel,
       CASE WHEN al.SnapshotID = (SELECT SnapshotID FROM gold_ref_snapshot) THEN 1 ELSE 0 END AS IsCurrentWeek,
       al.ApplicationID, ap.AppName, av.AppVersion,
       ap.AppName || '@' || COALESCE(av.AppVersion, '?') AS AppVersionLabel,
       al.PackageVersionID, pv.VersionKey, p.Name AS PackageName, pv.Version,
       al.AdvisoryID, a.OsvId, a.Summary, sev.Name AS Severity, sev.SortOrder AS SeveritySort, a.CvssScore,
       aav.FixedVersion,
       al.DependencyPath,
       'https://osv.dev/vulnerability/' || a.OsvId AS OsvUrl
FROM Alert al
JOIN Snapshot s              ON s.SnapshotID = al.SnapshotID
JOIN gold_dim_application ap ON ap.ApplicationID = al.ApplicationID
JOIN PackageVersion pv       ON pv.PackageVersionID = al.PackageVersionID
JOIN Package p               ON p.PackageID = pv.PackageID
JOIN Advisory a              ON a.AdvisoryID = al.AdvisoryID
JOIN Severity sev            ON sev.SeverityID = a.SeverityID
LEFT JOIN AdvisoryAffectedVersion aav ON aav.AdvisoryID = al.AdvisoryID AND aav.PackageVersionID = al.PackageVersionID
LEFT JOIN gold_app_version av ON av.SnapshotID = al.SnapshotID AND av.ApplicationID = al.ApplicationID;
