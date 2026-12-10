-- Relational model (design document section 5.3, ERD sheet "Relational").
-- SQLite version of the 19 Azure SQL tables, with the ERD's exact table and
-- column names, plus one extra table, DependencyEdge, which stands in for the
-- Gremlin DEPENDS_ON_<S> edges while no graph database exists.
PRAGMA foreign_keys = ON;

CREATE TABLE Severity (
    SeverityID   INTEGER PRIMARY KEY,
    Name         VARCHAR(10) NOT NULL UNIQUE,
    SortOrder    INTEGER NOT NULL
);

CREATE TABLE License (
    LicenseID      INTEGER PRIMARY KEY,
    SpdxExpression VARCHAR(200) NOT NULL UNIQUE
);

CREATE TABLE Package (
    PackageID          INTEGER PRIMARY KEY,
    PackageKey         VARCHAR(230) NOT NULL UNIQUE,
    Ecosystem          VARCHAR(10) NOT NULL DEFAULT 'npm',
    Name               VARCHAR(214) NOT NULL,
    Description        NVARCHAR(1000),
    RepositoryUrl      VARCHAR(400),
    FirstPublishedAt   DATETIME2,
    LastPublishedAt    DATETIME2,
    ScorecardScore     DECIMAL(3,1),
    ScorecardDate      DATE,
    RegistryModifiedAt DATETIME2
);

CREATE TABLE PackageVersion (
    PackageVersionID INTEGER PRIMARY KEY,
    PackageID        INTEGER NOT NULL REFERENCES Package(PackageID),
    VersionKey       VARCHAR(330) NOT NULL UNIQUE,
    Version          VARCHAR(100) NOT NULL,
    PublishedAt      DATETIME2,
    IsDeprecated     BIT NOT NULL DEFAULT 0,
    LicenseID        INTEGER REFERENCES License(LicenseID),
    DependentCount   INTEGER,
    UNIQUE (PackageID, Version)
);

CREATE TABLE Maintainer (
    MaintainerID INTEGER PRIMARY KEY,
    NpmUsername  VARCHAR(214) NOT NULL UNIQUE
);

CREATE TABLE PackageMaintainer (
    PackageID    INTEGER NOT NULL REFERENCES Package(PackageID),
    MaintainerID INTEGER NOT NULL REFERENCES Maintainer(MaintainerID),
    FirstSeenOn  DATE NOT NULL,
    LastSeenOn   DATE NOT NULL,
    PRIMARY KEY (PackageID, MaintainerID)
);

CREATE TABLE DownloadStat (
    PackageID INTEGER NOT NULL REFERENCES Package(PackageID),
    WeekStart DATE NOT NULL,
    Downloads BIGINT NOT NULL,
    PRIMARY KEY (PackageID, WeekStart)
);

CREATE TABLE Application (
    ApplicationID INTEGER PRIMARY KEY,
    PackageID     INTEGER NOT NULL UNIQUE REFERENCES Package(PackageID),
    Category      VARCHAR(30) NOT NULL,
    RemovedAt     DATETIME2
);

CREATE TABLE Snapshot (
    SnapshotID       INTEGER PRIMARY KEY,
    Label            VARCHAR(20) NOT NULL UNIQUE,
    SnapshotType     VARCHAR(10) NOT NULL,
    AsOfDate         DATE NOT NULL,
    ResolvedAt       DATETIME2 NOT NULL,
    IsFrozen         BIT NOT NULL,
    IsLive           BIT NOT NULL,
    ExpectedVertices INTEGER,
    ExpectedEdges    INTEGER
);

CREATE TABLE ClosureMember (
    SnapshotID       INTEGER NOT NULL REFERENCES Snapshot(SnapshotID),
    ApplicationID    INTEGER NOT NULL REFERENCES Application(ApplicationID),
    PackageVersionID INTEGER NOT NULL REFERENCES PackageVersion(PackageVersionID),
    Relation         VARCHAR(8) NOT NULL CHECK (Relation IN ('SELF','DIRECT','INDIRECT')),
    IsBundled        BIT NOT NULL DEFAULT 0,
    PRIMARY KEY (SnapshotID, ApplicationID, PackageVersionID)
);

CREATE TABLE ExposureDaily (
    SnapshotID         INTEGER NOT NULL REFERENCES Snapshot(SnapshotID),
    AsOfDate           DATE NOT NULL,
    VulnerablePackages INTEGER NOT NULL,
    VulnerableVersions INTEGER NOT NULL,
    AdvisoryRecords    INTEGER NOT NULL,
    ComputedAt         DATETIME2 NOT NULL,
    PRIMARY KEY (SnapshotID, AsOfDate)
);

CREATE TABLE GraphMetric (
    SnapshotID       INTEGER NOT NULL REFERENCES Snapshot(SnapshotID),
    PackageVersionID INTEGER NOT NULL REFERENCES PackageVersion(PackageVersionID),
    ApplicationCount INTEGER NOT NULL,
    MinDepth         INTEGER,
    ComputedAt       DATETIME2 NOT NULL,
    PRIMARY KEY (SnapshotID, PackageVersionID)
);

CREATE TABLE Advisory (
    AdvisoryID  INTEGER PRIMARY KEY,
    OsvId       VARCHAR(40) NOT NULL UNIQUE,
    RecordType  CHAR(4) NOT NULL,
    Summary     NVARCHAR(500),
    SeverityID  INTEGER NOT NULL REFERENCES Severity(SeverityID),
    CvssScore   DECIMAL(3,1),
    CvssVector  VARCHAR(120),
    PublishedAt DATETIME2 NOT NULL,
    ModifiedAt  DATETIME2 NOT NULL,
    WithdrawnAt DATETIME2
);

CREATE TABLE AdvisoryAffectedVersion (
    AdvisoryID       INTEGER NOT NULL REFERENCES Advisory(AdvisoryID),
    PackageVersionID INTEGER NOT NULL REFERENCES PackageVersion(PackageVersionID),
    FixedVersion     VARCHAR(100),
    FixPublishedAt   DATETIME2,
    FirstDetectedOn  DATE NOT NULL,
    PRIMARY KEY (AdvisoryID, PackageVersionID)
);

CREATE TABLE AdvisoryCwe (
    AdvisoryID INTEGER NOT NULL REFERENCES Advisory(AdvisoryID),
    CweId      VARCHAR(20) NOT NULL,
    PRIMARY KEY (AdvisoryID, CweId)
);

CREATE TABLE Alert (
    AlertID          INTEGER PRIMARY KEY,
    AdvisoryID       INTEGER NOT NULL REFERENCES Advisory(AdvisoryID),
    ApplicationID    INTEGER NOT NULL REFERENCES Application(ApplicationID),
    PackageVersionID INTEGER NOT NULL REFERENCES PackageVersion(PackageVersionID),
    SnapshotID       INTEGER NOT NULL REFERENCES Snapshot(SnapshotID),
    DependencyPath   NVARCHAR(1000),
    Status           VARCHAR(10) NOT NULL CHECK (Status IN ('NEW','ACK','RESOLVED','WITHDRAWN')),
    CreatedAt        DATETIME2 NOT NULL,
    UNIQUE (AdvisoryID, ApplicationID, PackageVersionID)
);

CREATE TABLE LoadBatch (
    LoadBatchID     INTEGER PRIMARY KEY,
    PipelineName    VARCHAR(50) NOT NULL,
    SnapshotID      INTEGER REFERENCES Snapshot(SnapshotID),
    Status          VARCHAR(10) NOT NULL,
    StartedAt       DATETIME2 NOT NULL,
    CompletedAt     DATETIME2,
    RowsRead        INTEGER,
    RowsWritten     INTEGER,
    WatermarkFromNs BIGINT,
    WatermarkToNs   BIGINT,
    RawPath         VARCHAR(400)
);

CREATE TABLE Watermark (
    SourceName     VARCHAR(50) PRIMARY KEY,
    LastModifiedNs BIGINT NOT NULL,
    LoadBatchID    INTEGER NOT NULL REFERENCES LoadBatch(LoadBatchID)
);

CREATE TABLE AdvisoryAudit (
    AuditID        INTEGER PRIMARY KEY,
    LoadBatchID    INTEGER NOT NULL REFERENCES LoadBatch(LoadBatchID),
    OsvId          VARCHAR(40) NOT NULL,
    Action         CHAR(6) NOT NULL,
    OldSeverityID  INTEGER,
    NewSeverityID  INTEGER,
    OldModifiedAt  DATETIME2,
    NewModifiedAt  DATETIME2,
    OldWithdrawnAt DATETIME2,
    NewWithdrawnAt DATETIME2,
    ActionTime     DATETIME2 NOT NULL
);

-- Not one of the 19 tables: local stand-in for the graph's DEPENDS_ON_<S>
-- edges (merged across the closures of a snapshot, design 6.2 step 3).
CREATE TABLE DependencyEdge (
    SnapshotID      INTEGER NOT NULL REFERENCES Snapshot(SnapshotID),
    ParentVersionID INTEGER NOT NULL REFERENCES PackageVersion(PackageVersionID),
    ChildVersionID  INTEGER NOT NULL REFERENCES PackageVersion(PackageVersionID),
    Requirement     VARCHAR(200),
    DependencyType  VARCHAR(12) NOT NULL,
    PRIMARY KEY (SnapshotID, ParentVersionID, ChildVersionID)
);

CREATE INDEX IX_ClosureMember_Version ON ClosureMember(PackageVersionID, SnapshotID);
CREATE INDEX IX_AAV_Version ON AdvisoryAffectedVersion(PackageVersionID);
CREATE INDEX IX_Edge_Child ON DependencyEdge(SnapshotID, ChildVersionID);
CREATE INDEX IX_PackageVersion_Package ON PackageVersion(PackageID);
CREATE INDEX IX_Alert_Snapshot ON Alert(SnapshotID);
