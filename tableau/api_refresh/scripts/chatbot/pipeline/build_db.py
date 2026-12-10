"""Build the local stores from the raw files (design section 7, steps 3 to 8).

Writes:
  data/scri.db                  SQLite: the 19 tables + DependencyEdge
  data/docs/advisories.jsonl    stand-in for the Cosmos DB "advisories" container
  data/docs/packages.jsonl      stand-in for the Cosmos DB "packages" container

Usage:
    python -m pipeline.build_db [--exposure-days 365]
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import sqlite3
from collections import defaultdict, deque
from pathlib import Path

from app.semver import osv_range_affects, parse
from pipeline.cvss import cvss3_base_score, severity_from_score
from pipeline.osv_extract import SELECTED
from pipeline.resolve_closures import CLOSURE_DIR
from pipeline.settings import DB_PATH, DOCS_DIR, RAW_DIR, SEEDS, package_key, version_key

SEVERITIES = ["UNKNOWN", "LOW", "MODERATE", "HIGH", "CRITICAL"]
SCHEMA = Path(__file__).with_name("schema.sql")


def doc_id(natural_key: str) -> str:
    """Cosmos DB / graph id: first 32 hex chars of SHA-256 of the natural key."""
    return hashlib.sha256(natural_key.encode()).hexdigest()[:32]


def iso(ts: str | None) -> str | None:
    """Normalise an ISO timestamp to 'YYYY-MM-DDTHH:MM:SS(.fff)Z' text."""
    return ts.replace("+00:00", "Z") if ts else None


def to_ns(ts: str) -> int:
    """OSV timestamps carry 0-9 fractional digits; compare them as integer ns."""
    ts = ts.rstrip("Z")
    main, _, frac = ts.partition(".")
    base = dt.datetime.fromisoformat(main).replace(tzinfo=dt.timezone.utc)
    return int(base.timestamp()) * 1_000_000_000 + int((frac + "000000000")[:9])


def load_npm(name: str) -> dict:
    path = RAW_DIR / "npm" / (name.replace("/", "__") + ".json.gz")
    if not path.exists():
        return {}
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


class Builder:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            db_path.unlink()
        self.db = sqlite3.connect(db_path)
        self.db.executescript(SCHEMA.read_text())
        self.now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        self.now_s = self.now.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.today = self.now.date().isoformat()
        self.package_ids: dict[str, int] = {}
        self.version_ids: dict[str, int] = {}
        self.version_pkg: dict[int, str] = {}
        self.license_ids: dict[str, int] = {}
        self.npm: dict[str, dict] = {}

    # ------------------------------------------------------------ reference
    def severities(self):
        self.db.executemany("INSERT INTO Severity VALUES (?,?,?)",
                            [(i + 1, n, i) for i, n in enumerate(SEVERITIES)])

    def license_id(self, spdx: str | None) -> int | None:
        if not spdx:
            return None
        spdx = spdx[:200]
        if spdx not in self.license_ids:
            cur = self.db.execute("INSERT INTO License (SpdxExpression) VALUES (?)", (spdx,))
            self.license_ids[spdx] = cur.lastrowid
        return self.license_ids[spdx]

    def package(self, name: str) -> int:
        if name in self.package_ids:
            return self.package_ids[name]
        meta = self.npm.setdefault(name, load_npm(name))
        times = {k: v for k, v in (meta.get("time") or {}).items() if k not in ("created", "modified")}
        cur = self.db.execute(
            "INSERT INTO Package (PackageKey, Ecosystem, Name, Description, RepositoryUrl,"
            " FirstPublishedAt, LastPublishedAt, RegistryModifiedAt) VALUES (?,?,?,?,?,?,?,?)",
            (package_key(name), "npm", name, (meta.get("description") or None) and meta["description"][:1000],
             (meta.get("repository") or None) and str(meta["repository"])[:400],
             iso((meta.get("time") or {}).get("created")),
             iso(max(times.values())) if times else None,
             iso((meta.get("time") or {}).get("modified"))))
        self.package_ids[name] = cur.lastrowid
        return cur.lastrowid

    def version(self, name: str, version: str) -> int:
        key = version_key(name, version)
        if key in self.version_ids:
            return self.version_ids[key]
        pid = self.package(name)
        meta = self.npm[name]
        cur = self.db.execute(
            "INSERT INTO PackageVersion (PackageID, VersionKey, Version, PublishedAt, IsDeprecated, LicenseID)"
            " VALUES (?,?,?,?,?,?)",
            (pid, key, version, iso((meta.get("time") or {}).get(version)),
             1 if version in (meta.get("deprecated") or {}) else 0,
             self.license_id((meta.get("versionLicense") or {}).get(version) or meta.get("license"))))
        self.version_ids[key] = cur.lastrowid
        self.version_pkg[cur.lastrowid] = name
        return cur.lastrowid

    # ------------------------------------------------------------ closures
    def closures(self):
        snaps = json.loads((CLOSURE_DIR / "snapshots.json").read_text())
        self.app_ids: dict[str, int] = {}
        for name, _, category in SEEDS:
            pid = self.package(name)
            cur = self.db.execute("INSERT INTO Application (PackageID, Category) VALUES (?,?)", (pid, category))
            self.app_ids[name] = cur.lastrowid

        self.snapshot_ids: dict[str, int] = {}
        self.snapshot_kind: dict[int, str] = {}
        self.roots: dict[int, dict[int, int]] = defaultdict(dict)  # snapshot -> app -> root version
        for snap in snaps:
            folder = CLOSURE_DIR / snap["code"]
            files = sorted(folder.glob("*.json")) if folder.exists() else []
            if not files:
                continue
            cur = self.db.execute(
                "INSERT INTO Snapshot (Label, SnapshotType, AsOfDate, ResolvedAt, IsFrozen, IsLive)"
                " VALUES (?,?,?,?,?,0)",
                (snap["code"], snap["kind"], snap["cutoff"], self.now_s, 1 if snap["frozen"] else 0))
            sid = cur.lastrowid
            self.snapshot_ids[snap["code"]] = sid
            self.snapshot_kind[sid] = snap["kind"]
            # One LoadBatch per snapshot (review issue 2).
            batch = self.db.execute(
                "INSERT INTO LoadBatch (PipelineName, SnapshotID, Status, StartedAt, RawPath)"
                " VALUES ('bulk_load', ?, 'RUNNING', ?, ?)",
                (sid, self.now_s, f"raw/closures/{snap['code']}/")).lastrowid
            members, edges, rows_read = [], {}, 0
            for f in files:
                data = json.loads(f.read_text())
                app_id = self.app_ids[data["application"]]
                rows_read += len(data["nodes"]) + len(data["edges"])
                for node in data["nodes"]:
                    vid = self.version(node["name"], node["version"])
                    members.append((sid, app_id, vid, node["relation"], 1 if node["bundled"] else 0))
                    if node["relation"] == "SELF":
                        self.roots[sid][app_id] = vid
                for e in data["edges"]:
                    p_name, p_ver = e["from"][4:].rsplit("@", 1)
                    c_name, c_ver = e["to"][4:].rsplit("@", 1)
                    pid, cid = self.version(p_name, p_ver), self.version(c_name, c_ver)
                    # Edges are merged across closures: one per pair (6.2 step 3).
                    edges.setdefault((pid, cid), (sid, pid, cid, e["requirement"][:200], e["type"]))
            self.db.executemany("INSERT OR IGNORE INTO ClosureMember VALUES (?,?,?,?,?)", members)
            self.db.executemany("INSERT INTO DependencyEdge VALUES (?,?,?,?,?)", list(edges.values()))
            self.db.execute("UPDATE LoadBatch SET RowsRead=?, RowsWritten=? WHERE LoadBatchID=?",
                            (rows_read, len(members) + len(edges), batch))

    # ------------------------------------------------------------ maintainers
    def maintainers(self):
        ids: dict[str, int] = {}
        rows = []
        for name, pid in self.package_ids.items():
            for user in self.npm.get(name, {}).get("maintainers", []):
                if user not in ids:
                    ids[user] = self.db.execute("INSERT INTO Maintainer (NpmUsername) VALUES (?)",
                                                (user[:214],)).lastrowid
                rows.append((pid, ids[user], self.today, self.today))
        self.db.executemany("INSERT OR IGNORE INTO PackageMaintainer VALUES (?,?,?,?)", rows)

    # ------------------------------------------------------------ advisories
    def advisories(self):
        versions_by_pkg: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for key, vid in self.version_ids.items():
            name, ver = key[4:].rsplit("@", 1)
            versions_by_pkg[name].append((ver, vid))

        batch = self.db.execute(
            "INSERT INTO LoadBatch (PipelineName, Status, StartedAt, RawPath)"
            " VALUES ('bulk_load_advisories', 'RUNNING', ?, 'raw/osv/all.zip')", (self.now_s,)).lastrowid
        self.advisory_batch = batch
        docs, max_ns, read = [], 0, 0
        with open(SELECTED, encoding="utf-8") as fh:
            for line in fh:
                rec = json.loads(line)
                read += 1
                docs.append(self._advisory(rec, versions_by_pkg, batch))
                max_ns = max(max_ns, to_ns(rec["modified"]))
        self.db.execute("INSERT INTO Watermark VALUES ('osv_npm', ?, ?)", (max_ns, batch))
        self.db.execute("UPDATE LoadBatch SET RowsRead=?, RowsWritten=?, WatermarkToNs=? WHERE LoadBatchID=?",
                        (read, len(docs), max_ns, batch))
        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        with open(DOCS_DIR / "advisories.jsonl", "w", encoding="utf-8") as out:
            for d in docs:
                out.write(json.dumps(d) + "\n")

    def _advisory(self, rec: dict, versions_by_pkg, batch: int) -> dict:
        osv_id = rec["id"]
        dbs = rec.get("database_specific") or {}
        vector = next((s["score"] for s in rec.get("severity") or [] if s.get("type") == "CVSS_V3"), None)
        vector = vector or next((s["score"] for s in rec.get("severity") or []), None)
        score = cvss3_base_score(vector) if vector else None
        sev = (dbs.get("severity") or "").upper()
        if osv_id.startswith("MAL-"):
            sev = "UNKNOWN"  # rule 12
        elif sev not in SEVERITIES:
            sev = severity_from_score(score)
        sev_id = SEVERITIES.index(sev) + 1
        record_type = osv_id.split("-", 1)[0][:4]
        summary = rec.get("summary") or (rec.get("details") or "").strip().split("\n")[0]
        cur = self.db.execute(
            "INSERT INTO Advisory (OsvId, RecordType, Summary, SeverityID, CvssScore, CvssVector,"
            " PublishedAt, ModifiedAt, WithdrawnAt) VALUES (?,?,?,?,?,?,?,?,?)",
            (osv_id, record_type, (summary or None) and summary[:500], sev_id, score,
             vector[:120] if vector else None, iso(rec.get("published") or rec["modified"]),
             iso(rec["modified"]), iso(rec.get("withdrawn"))))
        aid = cur.lastrowid
        self.db.execute(
            "INSERT INTO AdvisoryAudit (LoadBatchID, OsvId, Action, NewSeverityID, NewModifiedAt,"
            " NewWithdrawnAt, ActionTime) VALUES (?,?,?,?,?,?,?)",
            (batch, osv_id, "INSERT", sev_id, iso(rec["modified"]), iso(rec.get("withdrawn")), self.now_s))
        for cwe in dbs.get("cwe_ids") or []:
            self.db.execute("INSERT OR IGNORE INTO AdvisoryCwe VALUES (?,?)", (aid, cwe[:20]))

        packages, ranges_doc = set(), []
        for aff in rec.get("affected") or []:
            pkg = aff.get("package") or {}
            if pkg.get("ecosystem") != "npm":
                continue
            name = pkg.get("name")
            packages.add(name)
            listed = set(aff.get("versions") or [])
            ranges = [r for r in aff.get("ranges") or [] if r.get("type") in ("SEMVER", "ECOSYSTEM")]
            ranges_doc.append({"package": name, "ranges": [r.get("events") for r in ranges],
                               "versions": sorted(listed)[:50]})
            for ver, vid in versions_by_pkg.get(name, []):
                hit, fixed = ver in listed, None
                for r in ranges:
                    ok, fix = osv_range_affects(ver, r.get("events") or [])
                    if ok:
                        hit, fixed = True, fixed or fix
                if not hit:
                    continue
                fix_at = iso((self.npm.get(name) or load_npm(name)).get("time", {}).get(fixed)) if fixed else None
                self.db.execute("INSERT OR IGNORE INTO AdvisoryAffectedVersion VALUES (?,?,?,?,?)",
                                (aid, vid, fixed, fix_at, self.today))

        details = rec.get("details") or ""
        embed_text = f"{rec.get('summary') or ''}\n{details[:600]}".strip()
        return {
            "id": doc_id(osv_id),
            "osvId": osv_id,
            "aliases": rec.get("aliases") or [],
            "summary": rec.get("summary"),
            "details": details,
            "severity": sev,
            "cvssVector": vector,
            "cwe": dbs.get("cwe_ids") or [],
            "packages": sorted(packages),
            "affected": ranges_doc,
            "published": rec.get("published"),
            "modified": rec.get("modified"),
            "withdrawn": rec.get("withdrawn"),
            "references": [r.get("url") for r in rec.get("references") or []][:20],
            "embeddingText": embed_text,
            "textHash": hashlib.sha256(embed_text.encode()).hexdigest(),
            "osv": rec,
        }

    # ------------------------------------------------------------ packages documents
    def package_docs(self):
        maint = defaultdict(list)
        for pid, user in self.db.execute(
                "SELECT pm.PackageID, m.NpmUsername FROM PackageMaintainer pm JOIN Maintainer m USING (MaintainerID)"):
            maint[pid].append(user)
        with open(DOCS_DIR / "packages.jsonl", "w", encoding="utf-8") as out:
            for name, pid in sorted(self.package_ids.items()):
                meta = self.npm.get(name, {})
                text = " ".join([name, meta.get("description") or "", " ".join(meta.get("keywords") or []),
                                 meta.get("readme") or ""]).strip()
                times = {k: v for k, v in (meta.get("time") or {}).items() if k not in ("created", "modified")}
                out.write(json.dumps({
                    "id": doc_id(package_key(name)),
                    "packageKey": package_key(name),
                    "name": name,
                    "description": meta.get("description"),
                    "keywords": meta.get("keywords") or [],
                    "license": meta.get("license"),
                    "repository": meta.get("repository"),
                    "maintainers": maint.get(pid, []),
                    "latestVersion": (meta.get("distTags") or {}).get("latest"),
                    "lastPublished": max(times.values()) if times else None,
                    "deprecatedLatest": (meta.get("deprecated") or {}).get((meta.get("distTags") or {}).get("latest")),
                    "scorecard": None,
                    "downloads": None,
                    "rawBlobPath": f"raw/npm/{name.replace('/', '__')}.json.gz",
                    "embeddingText": text[:2000],
                    "textHash": hashlib.sha256(text.encode()).hexdigest(),
                }) + "\n")

    # ------------------------------------------------------------ derived tables
    def _children(self, sid: int) -> dict[int, list[int]]:
        kids = defaultdict(list)
        for p, c in self.db.execute("SELECT ParentVersionID, ChildVersionID FROM DependencyEdge WHERE SnapshotID=?",
                                    (sid,)):
            kids[p].append(c)
        return kids

    def _members(self, sid: int) -> dict[int, set[int]]:
        out = defaultdict(set)
        for app, vid in self.db.execute(
                "SELECT ApplicationID, PackageVersionID FROM ClosureMember WHERE SnapshotID=?", (sid,)):
            out[app].add(vid)
        return out

    def _bfs(self, root: int, kids, allowed: set[int]) -> dict[int, tuple[int, int | None]]:
        """Shortest paths from root inside one application's closure (review issue 5)."""
        seen = {root: (0, None)}
        q = deque([root])
        while q:
            v = q.popleft()
            for c in kids.get(v, ()):
                if c in allowed and c not in seen:
                    seen[c] = (seen[v][0] + 1, v)
                    q.append(c)
        return seen

    def graph_metrics(self):
        rows = []
        self.paths: dict[int, dict[int, dict]] = {}
        for sid in self.snapshot_ids.values():
            kids, members = self._children(sid), self._members(sid)
            app_count: dict[int, int] = defaultdict(int)
            min_depth: dict[int, int] = {}
            self.paths[sid] = {}
            for app, allowed in members.items():
                root = self.roots[sid].get(app)
                reach = self._bfs(root, kids, allowed)
                self.paths[sid][app] = reach
                for vid in allowed:
                    app_count[vid] += 1
                    if vid in reach:
                        d = reach[vid][0]
                        min_depth[vid] = min(d, min_depth.get(vid, d))
            rows += [(sid, vid, n, min_depth.get(vid), self.now_s) for vid, n in app_count.items()]
            v_count = len({v for m in members.values() for v in m})
            e_count = self.db.execute("SELECT COUNT(*) FROM DependencyEdge WHERE SnapshotID=?", (sid,)).fetchone()[0]
            self.db.execute("UPDATE Snapshot SET ExpectedVertices=?, ExpectedEdges=? WHERE SnapshotID=?",
                            (v_count, e_count, sid))
        self.db.executemany("INSERT INTO GraphMetric VALUES (?,?,?,?,?)", rows)

    def path_text(self, sid: int, app: int, vid: int) -> str | None:
        reach = self.paths[sid].get(app, {})
        if vid not in reach:
            return None
        chain, cur = [], vid
        while cur is not None:
            chain.append(cur)
            cur = reach[cur][1]
        keys = dict(self.db.execute("SELECT PackageVersionID, VersionKey FROM PackageVersion WHERE PackageVersionID IN (%s)"
                                    % ",".join("?" * len(chain)), chain).fetchall())
        return " > ".join(keys[v][4:] for v in reversed(chain))[:1000]

    def exposure_daily(self, days: int):
        """ExposureDaily for every snapshot. History before the build date is
        reconstructed from advisory publish dates (an advisory counts from the
        day it was published)."""
        rows = []
        exposures = self.db.execute(
            "SELECT cm.SnapshotID, pv.PackageID, aav.PackageVersionID, a.AdvisoryID, substr(a.PublishedAt,1,10)"
            " FROM ClosureMember cm JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID"
            " JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID"
            " WHERE a.WithdrawnAt IS NULL GROUP BY cm.SnapshotID, aav.PackageVersionID, a.AdvisoryID").fetchall()
        by_snap = defaultdict(list)
        for sid, pkg, vid, aid, pub in exposures:
            by_snap[sid].append((pkg, vid, aid, pub))
        start = self.now.date() - dt.timedelta(days=days - 1)
        for sid in self.snapshot_ids.values():
            for i in range(days):
                day = (start + dt.timedelta(days=i)).isoformat()
                live = [e for e in by_snap[sid] if e[3] <= day]
                rows.append((sid, day, len({e[0] for e in live}), len({e[1] for e in live}),
                             len({(e[1], e[2]) for e in live}), self.now_s))
        self.db.executemany("INSERT INTO ExposureDaily VALUES (?,?,?,?,?,?)", rows)

    def alerts(self):
        """Alerts for the live weekly snapshot (rule 17), with DependencyPath."""
        week = [sid for sid, kind in self.snapshot_kind.items() if kind == "WEEKLY"]
        if not week:
            return
        sid = week[0]
        rows = self.db.execute(
            "SELECT DISTINCT aav.AdvisoryID, cm.ApplicationID, cm.PackageVersionID"
            " FROM ClosureMember cm JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID"
            " JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID WHERE cm.SnapshotID=? AND a.WithdrawnAt IS NULL",
            (sid,)).fetchall()
        self.db.executemany(
            "INSERT INTO Alert (AdvisoryID, ApplicationID, PackageVersionID, SnapshotID, DependencyPath, Status, CreatedAt)"
            " VALUES (?,?,?,?,?, 'NEW', ?)",
            [(aid, app, vid, sid, self.path_text(sid, app, vid), self.now_s) for aid, app, vid in rows])

    def go_live(self):
        self.db.execute("UPDATE Snapshot SET IsLive = 1")
        self.db.execute("UPDATE LoadBatch SET Status='SUCCEEDED', CompletedAt=?", (self.now_s,))

    def run(self, exposure_days: int):
        self.severities()
        self.closures()
        self.maintainers()
        self.advisories()
        self.package_docs()
        self.graph_metrics()
        self.exposure_daily(exposure_days)
        self.alerts()
        self.go_live()
        self.db.commit()
        for (t,) in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
            print(f"{t:<26}{self.db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:>9}")
        self.db.execute("VACUUM")
        self.db.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exposure-days", type=int, default=365)
    args = ap.parse_args()
    Builder(DB_PATH).run(args.exposure_days)


if __name__ == "__main__":
    main()
