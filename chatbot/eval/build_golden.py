"""Build the golden question set: 50 questions whose correct answers come from SQL.

Each question carries the SQL that produced its expected facts, so the report can
show "SQL result" next to "agent answer". The SQL runs on the same relational
database the chatbot reads (SQLite or Azure SQL, picked by the same .env settings),
so the expected facts always match the data behind the answers.

    cd chatbot
    python -m eval.build_golden                 # writes eval/golden.jsonl
    python -m eval.build_golden --seed 7        # a different sample of questions

Question mix (50): advisory lookups 10, app exposure 9, "does advisory X affect my
app version" 8, package vulnerabilities 8, dependency paths 4, maintainers 3,
concentration 1, overview 2, trick questions with no answer in the data 5.
"""
from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

from app.config import Settings
from app.datasources.sql_relational import SqlRelationalStore

HERE = Path(__file__).resolve().parent
SEV_ORDER = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1}


def store_from_settings(s: Settings) -> SqlRelationalStore:
    if s.relational_backend == "azure_sql" and (s.sql_mirror_offline or s.sql_mirror):
        # Same store as the chatbot (factory.py): the local copy of Azure SQL, so building the golden
        # set reads the same data as the answers and does not connect to Azure (SQL_MIRROR_OFFLINE=true).
        from app.datasources.factory import build_stores
        return build_stores(s).relational
    if s.relational_backend == "azure_sql":
        return SqlRelationalStore.azure_sql(s.azure_sql_connection_string, s.azure_sql_driver)
    return SqlRelationalStore.sqlite(s.sqlite_path)


def bare(version_key: str) -> str:
    """npm:esbuild@0.21.5 -> esbuild@0.21.5 (what users and answers write)."""
    return version_key.split(":", 1)[1] if ":" in version_key else version_key


def split_key(version_key: str) -> tuple[str, str]:
    name, _, ver = bare(version_key).rpartition("@")
    return name, ver


def default_snapshot(rel: SqlRelationalStore, configured: str | None) -> str:
    """Same rule as Engine.reload_metadata: DEFAULT_SNAPSHOT, else the newest weekly, else the newest."""
    snaps = rel.live_snapshots()
    labels = {s.label for s in snaps}
    if configured in labels:
        return configured
    weekly = [s.label for s in snaps if s.snapshot_type == "WEEKLY"]
    return weekly[-1] if weekly else snaps[-1].label


# ------------------------------------------------------------------ SQL used for the expected facts
SQL_ADVISORY = """SELECT a.OsvId, sv.Name AS Severity, pv.VersionKey, aav.FixedVersion
FROM Advisory a
JOIN Severity sv ON sv.SeverityID = a.SeverityID
JOIN AdvisoryAffectedVersion aav ON aav.AdvisoryID = a.AdvisoryID
JOIN PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
WHERE a.OsvId = '{osv}'"""

SQL_EXPOSURE = """SELECT a.OsvId, sv.Name AS Severity, pv.VersionKey, aav.FixedVersion, cm.Relation
FROM ClosureMember cm
JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID
JOIN Application ap ON ap.ApplicationID = cm.ApplicationID
JOIN Package p ON p.PackageID = ap.PackageID
JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID
JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID
JOIN Severity sv ON sv.SeverityID = a.SeverityID
JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
WHERE p.Name = '{app}' AND s.Label = '{snapshot}' AND a.WithdrawnAt IS NULL"""

SQL_PACKAGE = """SELECT a.OsvId, sv.Name AS Severity, aav.FixedVersion
FROM AdvisoryAffectedVersion aav
JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID
JOIN Severity sv ON sv.SeverityID = a.SeverityID
JOIN PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID
WHERE pv.VersionKey = '{key}' AND a.WithdrawnAt IS NULL"""

SQL_CLOSURE_VERSION = """SELECT pv.VersionKey, cm.Relation
FROM ClosureMember cm
JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID
JOIN Application ap ON ap.ApplicationID = cm.ApplicationID
JOIN Package ap_p ON ap_p.PackageID = ap.PackageID
JOIN PackageVersion pv ON pv.PackageVersionID = cm.PackageVersionID
JOIN Package p ON p.PackageID = pv.PackageID
WHERE ap_p.Name = '{app}' AND p.Name = '{pkg}' AND s.Label = '{snapshot}'"""

SQL_MAINTAINER = """SELECT m.NpmUsername
FROM PackageMaintainer pm
JOIN Package p ON p.PackageID = pm.PackageID
JOIN Maintainer m ON m.MaintainerID = pm.MaintainerID
WHERE p.Name = '{pkg}'"""

SQL_CONCENTRATION = """SELECT pv.VersionKey, gm.ApplicationCount
FROM GraphMetric gm
JOIN Snapshot s ON s.SnapshotID = gm.SnapshotID
JOIN PackageVersion pv ON pv.PackageVersionID = gm.PackageVersionID
WHERE s.Label = '{snapshot}' AND gm.MinDepth > 0
ORDER BY gm.ApplicationCount DESC, pv.VersionKey"""

SQL_OVERVIEW = """SELECT COUNT(DISTINCT a.AdvisoryID) AS Advisories,
       COUNT(DISTINCT cm.ApplicationID) AS ExposedApplications
FROM ClosureMember cm
JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID
JOIN AdvisoryAffectedVersion aav ON aav.PackageVersionID = cm.PackageVersionID
JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID
WHERE s.Label = '{snapshot}' AND a.WithdrawnAt IS NULL"""

SQL_APPS = """SELECT p.Name FROM Application ap JOIN Package p ON p.PackageID = ap.PackageID
WHERE ap.RemovedAt IS NULL"""


def run(rel: SqlRelationalStore, sql: str) -> list[tuple]:
    # The values come from the database itself, not from users, so inlining them is safe;
    # it also makes the stored SQL copy-pasteable into the Azure Query editor.
    return rel._rows(sql)


def top_ids(rows: list[tuple], n: int = 3) -> list[str]:
    """The n most severe distinct advisory ids (rows: osv, severity, ...)."""
    best: dict[str, int] = {}
    for r in rows:
        best[r[0]] = max(best.get(r[0], 0), SEV_ORDER.get(str(r[1]).upper(), 0))
    return [o for o, _ in sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))][:n]


def id_set_fact(rows: list[tuple]) -> list[dict]:
    """For "list the advisories" questions: the answer must name min(3, n) correct ids, any of them.
    (Requiring an exact top 3 would punish a correct answer that breaks severity ties differently.)"""
    ids = sorted({r[0] for r in rows})
    if not ids:
        return []
    return [{"type": "id_set", "value": ids, "need": min(3, len(ids)), "most_severe": top_ids(rows)}]


def item(qid, category, question, sql, rows, facts, tools, intents, **extra) -> dict:
    return {"id": qid, "category": category, "question": question, "sql": sql,
            "sql_result": [list(map(lambda v: v if isinstance(v, (int, float)) or v is None else str(v), r))
                           for r in rows[:20]],
            "sql_row_count": len(rows), "expected_facts": facts,
            "expected_tools": tools, "expected_intents": intents, **extra}


def build(rel: SqlRelationalStore, snapshot: str, seed: int) -> list[dict]:
    rnd = random.Random(seed)
    out: list[dict] = []
    apps = sorted(r[0] for r in run(rel, SQL_APPS))

    # What every tracked app (at the version it has in each live snapshot) is exposed to.
    # A question that names "app version" is answered from the snapshot holding that version
    # (Engine._app_snapshot), so only versions found in exactly one snapshot are used, plus the
    # default snapshot itself; that keeps one unambiguous correct answer per question.
    infos = rel.applications()
    cands: list[tuple[str, str, str]] = []           # (app, snapshot, version)
    for a in infos:
        if a.name not in apps:
            continue
        count = defaultdict(int)
        for v in a.versions.values():
            count[v] += 1
        for snap, v in sorted(a.versions.items()):
            if count[v] == 1 or snap == snapshot:
                cands.append((a.name, snap, v))
    exposure: dict[tuple[str, str], list[tuple]] = {}
    for app, snap, _ in cands:
        exposure[(app, snap)] = run(rel, SQL_EXPOSURE.format(app=app, snapshot=snap))
    rnd.shuffle(cands)

    def spread(pool, n):
        """Pick n candidates, cycling through different apps first."""
        picked, seen = [], set()
        for rnd_pass in range(2):
            for c in pool:
                if len(picked) == n:
                    return picked
                if c in picked or (rnd_pass == 0 and c[0] in seen):
                    continue
                picked.append(c)
                seen.add(c[0])
        return picked

    # ---- 1. advisory lookups (10): advisories that reach at least one tracked app
    reach = sorted({r[0] for rows in exposure.values() for r in rows})
    for i, osv in enumerate(rnd.sample(reach, min(10, len(reach)))):
        sql = SQL_ADVISORY.format(osv=osv)
        rows = run(rel, sql)
        sev = rows[0][1]
        pkgs = sorted({split_key(r[2])[0] for r in rows})
        fixes = sorted({r[3] for r in rows if r[3]})
        facts = [{"type": "id", "value": osv}, {"type": "text", "value": sev},
                 {"type": "any_of", "value": pkgs, "label": "package"}]
        if fixes:
            facts.append({"type": "any_of", "value": fixes, "label": "fixed version"})
        out.append(item(f"adv-{i+1:02d}", "advisory",
                        f"What is {osv}? How severe is it and which version fixes it?",
                        sql, rows, facts, ["lookup_advisory"], ["advisory"]))

    # ---- 2. app exposure (9, one of them a clean app if there is one)
    exposed = [c for c in cands if exposure[(c[0], c[1])]]
    clean = [c for c in cands if not exposure[(c[0], c[1])]]
    picks = spread(exposed, 8 if clean else 9) + clean[:1]
    for i, (app, snap, ver) in enumerate(picks):
        sql = SQL_EXPOSURE.format(app=app, snapshot=snap)
        rows = exposure[(app, snap)]
        facts = id_set_fact(rows)
        out.append(item(f"app-{i+1:02d}", "app_exposure",
                        f"Is {app} {ver} affected by any known vulnerabilities? List the most severe ones.",
                        sql, rows, facts, ["app_exposure"], ["app"],
                        expected_verdict="yes" if rows else "no", answer_snapshot=snap))

    # ---- 3. "my project uses app V, does advisory X affect me" (6 yes + 2 no)
    used_pairs = set()
    k = 0
    for app, snap, ver in spread(exposed, 6):
        rows_all = exposure[(app, snap)]
        options = sorted({r[0] for r in rows_all} - used_pairs)
        if not options:
            continue
        osv = rnd.choice(options)
        used_pairs.add(osv)
        sql = SQL_EXPOSURE.format(app=app, snapshot=snap) + f" AND a.OsvId = '{osv}'"
        rows = run(rel, sql)
        facts = [{"type": "any_of", "value": sorted({bare(r[2]) for r in rows}), "label": "vulnerable package",
                  "match": "version_key"}]
        fixes = sorted({r[3] for r in rows if r[3]})
        if fixes:
            facts.append({"type": "any_of", "value": fixes, "label": "fixed version"})
        k += 1
        out.append(item(f"aff-{k:02d}", "affects_me", f"My project uses {app} {ver}. Does {osv} affect me?",
                        sql, rows, facts, ["lookup_advisory", "app_exposure", "dependency_paths"],
                        ["advisory"], expected_verdict="yes", answer_snapshot=snap))
    for app, snap, ver in spread([c for c in cands if c not in picks], 8 - k):
        mine = {r[0] for r in exposure[(app, snap)]}
        other = [o for o in reach if o not in mine]
        osv = rnd.choice(other)
        sql = SQL_EXPOSURE.format(app=app, snapshot=snap) + f" AND a.OsvId = '{osv}'"
        k += 1
        out.append(item(f"aff-{k:02d}", "affects_me", f"My project uses {app} {ver}. Does {osv} affect me?",
                        sql, [], [], ["lookup_advisory", "app_exposure", "dependency_paths"],
                        ["advisory"], expected_verdict="no", answer_snapshot=snap))

    # ---- 4. package vulnerabilities (8): vulnerable versions found in the closures
    vkeys = sorted({r[2] for rows in exposure.values() for r in rows})
    vkeys = [v for v in vkeys if split_key(v)[0] not in apps] or vkeys   # dependencies, not the apps
    for i, key in enumerate(rnd.sample(vkeys, min(8, len(vkeys)))):
        sql = SQL_PACKAGE.format(key=key)
        rows = run(rel, sql)
        name, ver = split_key(key)
        out.append(item(f"pkg-{i+1:02d}", "package", f"Which known vulnerabilities affect {name}@{ver}?",
                        sql, rows, id_set_fact(rows),
                        ["package_info", "search_advisories"], ["package"]))

    # ---- 5. dependency paths (4): which version of a vulnerable package an app pulls in
    n = 0
    seen_apps = set()
    for app, snap, ver in exposed:
        if n == 4 or app in seen_apps:
            continue
        pkgs = sorted({split_key(r[2])[0] for r in exposure[(app, snap)] if r[4] in ("DIRECT", "INDIRECT")})
        rnd.shuffle(pkgs)
        for pkg in pkgs:
            sql = SQL_CLOSURE_VERSION.format(app=app, pkg=pkg, snapshot=snap)
            rows = run(rel, sql)
            if len({r[0] for r in rows}) != 1:   # keep questions with one unambiguous answer
                continue
            seen_apps.add(app)
            n += 1
            out.append(item(f"path-{n:02d}", "dependency_path",
                            f"Which version of {pkg} does {app} {ver} use, and through which dependency path?",
                            sql, rows, [{"type": "version_key", "value": bare(rows[0][0])}],
                            ["dependency_paths", "app_exposure", "package_info"], ["package", "app"],
                            answer_snapshot=snap))
            break

    # ---- 6. maintainers (3): packages in the closures with 1-3 maintainers
    names = sorted({split_key(k)[0] for k in vkeys})
    rnd.shuffle(names)
    n = 0
    for pkg in names:
        if n == 3:
            break
        sql = SQL_MAINTAINER.format(pkg=pkg)
        rows = run(rel, sql)
        if not 1 <= len(rows) <= 3:
            continue
        n += 1
        out.append(item(f"mnt-{n:02d}", "maintainer", f"Who maintains the npm package {pkg}?",
                        sql, rows, [{"type": "text", "value": r[0]} for r in sorted(rows)][:2],
                        ["maintainer_risk", "package_info"], ["maintainer", "package"]))

    # ---- 7. concentration (1)
    sql = SQL_CONCENTRATION.format(snapshot=snapshot)
    rows = run(rel, sql)
    out.append(item("conc-01", "concentration",
                    "Which package versions do the most tracked tools depend on? Give the top 3.",
                    sql, rows, [{"type": "version_key", "value": bare(r[0])} for r in rows[:3]],
                    ["dependency_concentration"], ["concentration"]))

    # ---- 8. overview (2)
    sql = SQL_OVERVIEW.format(snapshot=snapshot)
    rows = run(rel, sql)
    out.append(item("ovw-01", "overview",
                    f"How many distinct advisories affect the tracked tools in the {snapshot} snapshot?",
                    sql, rows, [{"type": "number", "value": int(rows[0][0])}],
                    ["snapshot_overview"], ["overview"]))
    out.append(item("ovw-02", "overview", "How many tools does this assistant track?",
                    SQL_APPS, [(a,) for a in apps], [{"type": "number", "value": len(apps)}],
                    ["list_tracked_tools"], ["overview", "search"]))

    # ---- 9. trick questions (5): nothing in the data, the right answer is "not found"
    tricks = [
        "What is GHSA-2222-3333-4444 and how severe is it?",
        "Which vulnerabilities affect the npm package superfastjsonx@1.2.3?",
        "Tell me about CVE-2099-12345.",
        f"My project uses {apps[0]} 99.0.0. Is it affected by anything?",
        "What's the weather in Boston today?",
    ]
    for i, q in enumerate(tricks):
        out.append(item(f"trick-{i+1:02d}", "trick", q, "-- no rows expected", [], [],
                        [], [], expected_verdict="not_found"))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(HERE / "golden.jsonl"))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--snapshot", help="snapshot label (default: the chatbot's default snapshot)")
    args = ap.parse_args()

    s = Settings()
    rel = store_from_settings(s)
    snapshot = args.snapshot or default_snapshot(rel, s.default_snapshot)
    items = build(rel, snapshot, args.seed)
    with open(args.out, "w", encoding="utf-8") as f:
        for it in items:
            it["snapshot"] = snapshot
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    by = defaultdict(int)
    for it in items:
        by[it["category"]] += 1
    print(f"{len(items)} questions from {s.relational_backend} (snapshot {snapshot}) -> {args.out}")
    print("  " + ", ".join(f"{k} {v}" for k, v in by.items()))


if __name__ == "__main__":
    main()
