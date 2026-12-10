"""RelationalStore over the 19-table schema.

The same SQL runs on SQLite (local, offline) and on Azure SQL through pyodbc:
both use "?" placeholders, and the queries avoid dialect-specific syntax
(no LIMIT/TOP; rows are trimmed in Python).
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections import defaultdict
from typing import Callable

from app.datasources.base import (
    AdvisoryFacts, AffectedVersion, ApplicationInfo, ClosureHit, PackageFacts, SnapshotInfo,
)

LIVE_ADVISORY = "a.WithdrawnAt IS NULL"
RETRY_WAITS = (0, 5, 15, 30, 30)    # seconds before each retry: about 80 s, enough for a serverless resume
_TRANSIENT = ("40613", "40197", "40501", "49918", "not connected", "communication link", "connection",
              "08s01", "08001", "tcp provider", "20002", "20003", "20006", "20009", "20047", "timeout",
              "timed out", "closed")

log = logging.getLogger(__name__)


def _transient(exc: Exception) -> bool:
    """A lost or not-yet-available connection, as opposed to a bad query."""
    if isinstance(exc, sqlite3.Error):
        return False
    text = f"{type(exc).__name__} {exc}".lower()
    return any(t in text for t in _TRANSIENT)


def _marks(values) -> str:
    return ",".join("?" * len(values)) or "NULL"


class SqlRelationalStore:
    def __init__(self, connect: Callable[[], object]):
        # One connection per thread: sqlite3 and pyodbc connections are not
        # safe to share across the web server's worker threads.
        self._connect = connect
        self._local = threading.local()
        # Bumped by reset_connections(): each thread then opens a fresh connection on its next
        # query (used when the local mirror file is replaced by a newer download).
        self._generation = 0

    def reset_connections(self) -> None:
        self._generation += 1

    @classmethod
    def sqlite(cls, path: str) -> "SqlRelationalStore":
        uri = f"file:{path}?mode=ro"
        return cls(lambda: sqlite3.connect(uri, uri=True, check_same_thread=False))

    @classmethod
    def azure_sql(cls, connection_string: str, driver: str = "pyodbc") -> "SqlRelationalStore":
        """driver: pyodbc (ODBC Driver 18, as on App Service) or pymssql (no system driver or
        OpenSSL needed, handy on a Mac). Both take the same ODBC-style connection string."""
        if driver == "pymssql":
            return cls(lambda: _PymssqlConnection(connection_string))
        import pyodbc  # optional dependency, only for Azure SQL

        # Without this the ODBC driver manager keeps "closed" connections open in a pool, and an
        # open session stops a serverless database from auto-pausing.
        pyodbc.pooling = False

        return cls(lambda: pyodbc.connect(connection_string, readonly=True))

    def _rows(self, sql: str, params=()) -> list[tuple]:
        # Azure SQL serverless pauses when idle: a cached connection then fails ("Not connected",
        # "communication link failure"), and new ones get 40613 for a minute while it wakes up.
        # So on a connection error, drop the connection and retry with a fresh one.
        for attempt, wait in enumerate(RETRY_WAITS):
            conn = getattr(self._local, "conn", None)
            if conn is not None and getattr(self._local, "generation", 0) != self._generation:
                try:
                    conn.close()
                except Exception:
                    pass
                conn = self._local.conn = None
            try:
                if conn is None:
                    conn = self._local.conn = self._connect()
                    self._local.generation = self._generation
                cur = conn.cursor()
                cur.execute(sql, list(params))
                return [tuple(r) for r in cur.fetchall()]
            except Exception as exc:  # driver-specific error classes
                if not _transient(exc) or attempt == len(RETRY_WAITS) - 1:
                    raise
                log.warning("SQL connection lost (%s); reconnecting in %ss", str(exc)[:120], wait)
                self._local.conn = None
                try:
                    conn.close()
                except Exception:
                    pass
                time.sleep(wait)
        raise AssertionError("unreachable")

    # ------------------------------------------------------------ snapshots / apps
    def live_snapshots(self) -> list[SnapshotInfo]:
        rows = self._rows("SELECT Label, SnapshotType, AsOfDate, IsLive FROM Snapshot WHERE IsLive = 1"
                          " ORDER BY AsOfDate")
        return [SnapshotInfo(r[0], r[1], str(r[2])[:10], bool(r[3])) for r in rows]

    def applications(self) -> list[ApplicationInfo]:
        apps: dict[str, ApplicationInfo] = {}
        for name, cat in self._rows(
                "SELECT p.Name, ap.Category FROM Application ap JOIN Package p ON p.PackageID = ap.PackageID"
                " WHERE ap.RemovedAt IS NULL ORDER BY ap.ApplicationID"):
            apps[name] = ApplicationInfo(name, cat)
        for name, label, ver in self._rows(
                "SELECT p.Name, s.Label, pv.Version FROM ClosureMember cm"
                " JOIN Application ap ON ap.ApplicationID = cm.ApplicationID"
                " JOIN Package p ON p.PackageID = ap.PackageID"
                " JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID"
                " JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID"
                " WHERE cm.Relation = 'SELF' AND s.IsLive = 1"):
            if name in apps:
                apps[name].versions[label] = ver
        return list(apps.values())

    # ------------------------------------------------------------ advisories
    def advisory_facts(self, osv_ids: list[str]) -> dict[str, AdvisoryFacts]:
        if not osv_ids:
            return {}
        out: dict[str, AdvisoryFacts] = {}
        for r in self._rows(
                "SELECT a.OsvId, a.Summary, sv.Name, a.CvssScore, a.CvssVector, a.PublishedAt, a.ModifiedAt,"
                " a.WithdrawnAt FROM Advisory a JOIN Severity sv ON sv.SeverityID = a.SeverityID"
                f" WHERE a.OsvId IN ({_marks(osv_ids)})", osv_ids):
            out[r[0]] = AdvisoryFacts(r[0], r[1], r[2], float(r[3]) if r[3] is not None else None, r[4],
                                      _s(r[5]), _s(r[6]), _s(r[7]))
        for osv, cwe in self._rows(
                "SELECT a.OsvId, c.CweId FROM AdvisoryCwe c JOIN Advisory a ON a.AdvisoryID = c.AdvisoryID"
                f" WHERE a.OsvId IN ({_marks(osv_ids)})", osv_ids):
            out[osv].cwe_ids.append(cwe)
        return out

    def find_advisory_ids(self, alias_or_id: str) -> list[str]:
        return [r[0] for r in self._rows("SELECT OsvId FROM Advisory WHERE OsvId = ?", [alias_or_id])]

    def affected_versions(self, osv_ids: list[str]) -> list[AffectedVersion]:
        if not osv_ids:
            return []
        return [AffectedVersion(r[0], r[1], r[2], _s(r[3])) for r in self._rows(
            "SELECT a.OsvId, pv.VersionKey, aav.FixedVersion, aav.FixPublishedAt"
            " FROM AdvisoryAffectedVersion aav JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID"
            " JOIN PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID"
            f" WHERE a.OsvId IN ({_marks(osv_ids)})", osv_ids)]

    def closure_hits(self, version_keys: list[str], snapshots: list[str]) -> list[ClosureHit]:
        if not version_keys or not snapshots:
            return []
        rows = self._rows(
            "SELECT s.Label, p.Name, rv.Version, pv.VersionKey, cm.Relation"
            " FROM ClosureMember cm"
            " JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID"
            " JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID"
            " JOIN Application ap ON ap.ApplicationID = cm.ApplicationID"
            " JOIN Package p ON p.PackageID = ap.PackageID"
            " JOIN ClosureMember root ON root.SnapshotID = cm.SnapshotID AND root.ApplicationID = cm.ApplicationID"
            "   AND root.Relation = 'SELF'"
            " JOIN PackageVersion rv ON rv.PackageVersionID = root.PackageVersionID"
            f" WHERE pv.VersionKey IN ({_marks(version_keys)}) AND s.Label IN ({_marks(snapshots)})"
            " AND s.IsLive = 1 AND ap.RemovedAt IS NULL",
            [*version_keys, *snapshots])
        return [ClosureHit(*r) for r in rows]

    def app_exposures(self, application: str, snapshot: str) -> list[tuple[AffectedVersion, str]]:
        rows = self._rows(
            "SELECT a.OsvId, pv.VersionKey, aav.FixedVersion, aav.FixPublishedAt, cm.Relation"
            " FROM ClosureMember cm"
            " JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID"
            " JOIN Application ap ON ap.ApplicationID = cm.ApplicationID"
            " JOIN Package p ON p.PackageID = ap.PackageID"
            " JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID"
            " JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID"
            " JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID"
            f" WHERE p.Name = ? AND s.Label = ? AND s.IsLive = 1 AND {LIVE_ADVISORY}",
            [application, snapshot])
        return [(AffectedVersion(r[0], r[1], r[2], _s(r[3])), r[4]) for r in rows]

    # ------------------------------------------------------------ packages
    def package_facts(self, package_keys: list[str]) -> dict[str, PackageFacts]:
        if not package_keys:
            return {}
        out: dict[str, PackageFacts] = {}
        for r in self._rows(
                "SELECT p.PackageKey, p.Name, p.Description, p.FirstPublishedAt, p.LastPublishedAt, p.RepositoryUrl,"
                " p.PackageID FROM Package p"
                f" WHERE p.PackageKey IN ({_marks(package_keys)})", package_keys):
            out[r[0]] = PackageFacts(r[0], r[1], r[2], [], _s(r[3]), _s(r[4]), r[5])
        maint = defaultdict(list)
        for key, user in self._rows(
                "SELECT p.PackageKey, m.NpmUsername FROM PackageMaintainer pm"
                " JOIN Package p ON p.PackageID = pm.PackageID JOIN Maintainer m ON m.MaintainerID = pm.MaintainerID"
                f" WHERE p.PackageKey IN ({_marks(package_keys)})", package_keys):
            maint[key].append(user)
        for key, facts in out.items():
            facts.maintainers = sorted(maint.get(key, []))
        return out

    def package_versions(self, package_key: str) -> list[tuple[str, str | None]]:
        return [(r[0], _s(r[1])) for r in self._rows(
            "SELECT pv.Version, pv.PublishedAt FROM PackageVersion pv JOIN Package p ON p.PackageID = pv.PackageID"
            " WHERE p.PackageKey = ?", [package_key])]

    def packages_by_maintainer(self, username: str) -> list[str]:
        return [r[0] for r in self._rows(
            "SELECT p.PackageKey FROM PackageMaintainer pm JOIN Maintainer m ON m.MaintainerID = pm.MaintainerID"
            " JOIN Package p ON p.PackageID = pm.PackageID WHERE m.NpmUsername = ? ORDER BY p.PackageKey",
            [username])]

    def maintainer_names(self) -> list[str]:
        return [r[0] for r in self._rows("SELECT NpmUsername FROM Maintainer")]

    def concentration(self, snapshot: str, top: int = 10) -> list[tuple[str, int]]:
        rows = self._rows(
            "SELECT pv.VersionKey, gm.ApplicationCount FROM GraphMetric gm"
            " JOIN Snapshot s ON s.SnapshotID = gm.SnapshotID"
            " JOIN PackageVersion pv ON pv.PackageVersionID = gm.PackageVersionID"
            " WHERE s.Label = ? AND gm.MinDepth > 0 ORDER BY gm.ApplicationCount DESC, pv.VersionKey",
            [snapshot])
        return [(r[0], int(r[1])) for r in rows[:top]]

    def snapshot_summary(self, snapshot: str) -> dict:
        r = self._rows(
            "SELECT COUNT(DISTINCT cm.PackageVersionID), COUNT(DISTINCT cm.ApplicationID)"
            " FROM ClosureMember cm JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID WHERE s.Label = ?",
            [snapshot])[0]
        exp = self._rows(
            "SELECT COUNT(DISTINCT cm.ApplicationID), COUNT(DISTINCT cm.PackageVersionID), COUNT(DISTINCT a.AdvisoryID)"
            " FROM ClosureMember cm JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID"
            " JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID"
            f" JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID WHERE s.Label = ? AND {LIVE_ADVISORY}",
            [snapshot])[0]
        sev = self._rows(
            "SELECT sv.Name, COUNT(DISTINCT a.AdvisoryID) FROM ClosureMember cm"
            " JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID"
            " JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID"
            " JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID JOIN Severity sv ON sv.SeverityID = a.SeverityID"
            f" WHERE s.Label = ? AND {LIVE_ADVISORY} GROUP BY sv.Name, sv.SortOrder ORDER BY sv.SortOrder DESC",
            [snapshot])
        return {"snapshot": snapshot, "versions": r[0], "applications": r[1], "exposedApplications": exp[0],
                "vulnerableVersions": exp[1], "advisories": exp[2], "bySeverity": dict(sev)}

    def alerts(self, snapshot: str | None = None) -> list[dict]:
        sql = ("SELECT a.OsvId, p.Name, pv.VersionKey, s.Label, al.Status, al.DependencyPath, sv.Name, al.CreatedAt"
               " FROM Alert al JOIN Advisory a ON a.AdvisoryID = al.AdvisoryID"
               " JOIN Severity sv ON sv.SeverityID = a.SeverityID"
               " JOIN Application ap ON ap.ApplicationID = al.ApplicationID JOIN Package p ON p.PackageID = ap.PackageID"
               " JOIN PackageVersion pv ON pv.PackageVersionID = al.PackageVersionID"
               " JOIN Snapshot s ON s.SnapshotID = al.SnapshotID")
        params = []
        if snapshot:
            sql += " WHERE s.Label = ?"
            params.append(snapshot)
        keys = ["osvId", "application", "versionKey", "snapshot", "status", "dependencyPath", "severity", "createdAt"]
        return [dict(zip(keys, r)) for r in self._rows(sql + " ORDER BY sv.SortOrder DESC", params)]

    # ------------------------------------------------------------ graph stand-in
    def edges(self, snapshot: str) -> list[tuple[str, str, str | None, str]]:
        """(parent versionKey, child versionKey, requirement, type); used by the local graph."""
        return self._rows(
            "SELECT p.VersionKey, c.VersionKey, e.Requirement, e.DependencyType FROM DependencyEdge e"
            " JOIN Snapshot s ON s.SnapshotID = e.SnapshotID"
            " JOIN PackageVersion p ON p.PackageVersionID = e.ParentVersionID"
            " JOIN PackageVersion c ON c.PackageVersionID = e.ChildVersionID WHERE s.Label = ?", [snapshot])

    def closure(self, application: str, snapshot: str) -> tuple[str | None, set[str]]:
        """(root versionKey, all versionKeys) of one application's closure."""
        root, members = None, set()
        for key, rel in self._rows(
                "SELECT pv.VersionKey, cm.Relation FROM ClosureMember cm"
                " JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID"
                " JOIN Application ap ON ap.ApplicationID = cm.ApplicationID JOIN Package p ON p.PackageID = ap.PackageID"
                " JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID"
                " WHERE p.Name = ? AND s.Label = ?", [application, snapshot]):
            members.add(key)
            if rel == "SELF":
                root = key
        return root, members

    def package_names(self) -> list[str]:
        return [r[0] for r in self._rows("SELECT Name FROM Package")]


class _PymssqlConnection:
    """pymssql behind the small part of the DB-API this store uses. pymssql takes %s placeholders,
    so each "?" is rewritten (the queries here contain no literal "?" or "%")."""

    def __init__(self, connection_string: str):
        import pymssql

        parts = {}
        for item in connection_string.split(";"):
            if "=" in item:
                k, v = item.split("=", 1)
                parts[k.strip().lower()] = v.strip()
        server = parts.get("server", "").removeprefix("tcp:")
        host, _, port = server.partition(",")
        self._conn = pymssql.connect(
            server=host, port=port or "1433", user=parts.get("uid") or parts.get("user id"),
            password=parts.get("pwd") or parts.get("password"),
            database=parts.get("database") or parts.get("initial catalog"),
            login_timeout=int(parts.get("connection timeout", "60")), tds_version="7.4")

    def cursor(self):
        return _PymssqlCursor(self._conn.cursor())

    def close(self):
        self._conn.close()


class _PymssqlCursor:
    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql, params=()):
        params = tuple(params)
        return self._cur.execute(sql.replace("?", "%s"), params or None)

    def fetchall(self):
        return self._cur.fetchall()

    def fetchmany(self, size):
        return self._cur.fetchmany(size)

    @property
    def description(self):
        return self._cur.description


def _s(value) -> str | None:
    """Datetime values come back as text from SQLite and as datetime from pyodbc."""
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)
