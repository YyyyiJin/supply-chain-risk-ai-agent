-- Minimal SQLite version of the 19 ERD tables (plus DependencyEdge), used only
-- by the test fixture. The real database is built by the chatbot module
-- (/mnt/project-files/chatbot/data/scri.db) with the same names.

CREATE TABLE Severity (SeverityID INTEGER PRIMARY KEY, Name TEXT UNIQUE, SortOrder INTEGER);
CREATE TABLE License (LicenseID INTEGER PRIMARY KEY, SpdxExpression TEXT UNIQUE);
CREATE TABLE Package (
  PackageID INTEGER PRIMARY KEY, PackageKey TEXT UNIQUE, Ecosystem TEXT, Name TEXT,
  Description TEXT, RepositoryUrl TEXT, FirstPublishedAt TEXT, LastPublishedAt TEXT,
  ScorecardScore REAL, ScorecardDate TEXT, RegistryModifiedAt TEXT);
CREATE TABLE PackageVersion (
  PackageVersionID INTEGER PRIMARY KEY, PackageID INTEGER REFERENCES Package, VersionKey TEXT UNIQUE,
  Version TEXT, PublishedAt TEXT, IsDeprecated INTEGER, LicenseID INTEGER REFERENCES License,
  DependentCount INTEGER, UNIQUE (PackageID, Version));
CREATE TABLE Maintainer (MaintainerID INTEGER PRIMARY KEY, NpmUsername TEXT UNIQUE);
CREATE TABLE PackageMaintainer (
  PackageID INTEGER REFERENCES Package, MaintainerID INTEGER REFERENCES Maintainer,
  FirstSeenOn TEXT, LastSeenOn TEXT, PRIMARY KEY (PackageID, MaintainerID));
CREATE TABLE DownloadStat (PackageID INTEGER REFERENCES Package, WeekStart TEXT, Downloads INTEGER,
  PRIMARY KEY (PackageID, WeekStart));
CREATE TABLE Application (ApplicationID INTEGER PRIMARY KEY, PackageID INTEGER UNIQUE REFERENCES Package,
  Category TEXT, RemovedAt TEXT);
CREATE TABLE Snapshot (SnapshotID INTEGER PRIMARY KEY, Label TEXT UNIQUE, SnapshotType TEXT, AsOfDate TEXT,
  ResolvedAt TEXT, IsFrozen INTEGER, IsLive INTEGER, ExpectedVertices INTEGER, ExpectedEdges INTEGER);
CREATE TABLE ClosureMember (SnapshotID INTEGER, ApplicationID INTEGER, PackageVersionID INTEGER,
  Relation TEXT, IsBundled INTEGER, PRIMARY KEY (SnapshotID, ApplicationID, PackageVersionID));
CREATE TABLE ExposureDaily (SnapshotID INTEGER, AsOfDate TEXT, VulnerablePackages INTEGER,
  VulnerableVersions INTEGER, AdvisoryRecords INTEGER, ComputedAt TEXT, PRIMARY KEY (SnapshotID, AsOfDate));
CREATE TABLE GraphMetric (SnapshotID INTEGER, PackageVersionID INTEGER, ApplicationCount INTEGER,
  MinDepth INTEGER, ComputedAt TEXT, PRIMARY KEY (SnapshotID, PackageVersionID));
CREATE TABLE Advisory (AdvisoryID INTEGER PRIMARY KEY, OsvId TEXT UNIQUE, RecordType TEXT, Summary TEXT,
  SeverityID INTEGER REFERENCES Severity, CvssScore REAL, CvssVector TEXT, PublishedAt TEXT,
  ModifiedAt TEXT, WithdrawnAt TEXT);
CREATE TABLE AdvisoryAffectedVersion (AdvisoryID INTEGER, PackageVersionID INTEGER, FixedVersion TEXT,
  FixPublishedAt TEXT, FirstDetectedOn TEXT, PRIMARY KEY (AdvisoryID, PackageVersionID));
CREATE TABLE AdvisoryCwe (AdvisoryID INTEGER, CweId TEXT, PRIMARY KEY (AdvisoryID, CweId));
CREATE TABLE Alert (AlertID INTEGER PRIMARY KEY, AdvisoryID INTEGER, ApplicationID INTEGER,
  PackageVersionID INTEGER, SnapshotID INTEGER, DependencyPath TEXT, Status TEXT, CreatedAt TEXT,
  UNIQUE (AdvisoryID, ApplicationID, PackageVersionID));
CREATE TABLE LoadBatch (LoadBatchID INTEGER PRIMARY KEY, PipelineName TEXT, SnapshotID INTEGER, Status TEXT,
  StartedAt TEXT, CompletedAt TEXT, RowsRead INTEGER, RowsWritten INTEGER, WatermarkFromNs INTEGER,
  WatermarkToNs INTEGER, RawPath TEXT);
CREATE TABLE Watermark (SourceName TEXT PRIMARY KEY, LastModifiedNs INTEGER, LoadBatchID INTEGER);
CREATE TABLE AdvisoryAudit (AuditID INTEGER PRIMARY KEY, LoadBatchID INTEGER, OsvId TEXT, Action TEXT,
  OldSeverityID INTEGER, NewSeverityID INTEGER, OldModifiedAt TEXT, NewModifiedAt TEXT,
  OldWithdrawnAt TEXT, NewWithdrawnAt TEXT, ActionTime TEXT);
-- Local stand-in for the Gremlin DEPENDS_ON_<S> edges (chatbot module extension).
CREATE TABLE DependencyEdge (SnapshotID INTEGER, ParentVersionID INTEGER, ChildVersionID INTEGER,
  Requirement TEXT, DependencyType TEXT, PRIMARY KEY (SnapshotID, ParentVersionID, ChildVersionID));
