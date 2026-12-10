"""Daily freshness check: does the running chatbot answer from today's data?

Read-only. Run it after each daily pipeline run, with the chatbot already running:

    python scripts/check_freshness.py

What it does:
  1. Reads the newest LoadBatch with PipelineName='daily' from the relational store
     (Azure SQL or SQLite, from the same .env as the chatbot) and stops if that run
     did not succeed (or, with --expect-today, if it did not finish today, UTC).
  2. Takes the advisories that run changed (AdvisoryAudit rows of that batch) and works
     out what the answer should contain, straight from SQL:
       - the advisory's current severity,
       - the tracked tools (applications) whose tree installs an affected version in the
         chatbot's default snapshot,
       - the fixed versions.
  3. Asks the chatbot "What happened to these advisories that changed since the last
     run: ...?" (in groups of 8, the most one answer expands) and checks that each
     advisory's part of the answer shows that severity, those tools and those fixed versions.
  4. Appends the result to logs/freshness.log and writes the full answers to
     logs/freshness-batch<N>.md. Exit code 0 = pass, 1 = a check failed, 2 = could not run.

Nothing is written to any database. Options: --help.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402  (loads .env)
from app.datasources.sql_relational import SqlRelationalStore  # noqa: E402

SUCCESS = {"SUCCEEDED", "SUCCESS", "SUCCEED", "COMPLETED", "COMPLETE", "DONE", "OK"}
GROUP = 8          # the chatbot expands at most 8 advisories in one answer
FIX_SHOWN = 4      # the answer lists fixes for at most 4 packages per advisory


# ---------------------------------------------------------------- SQL (read-only)

def open_store() -> SqlRelationalStore:
    if settings.relational_backend == "azure_sql":
        if not settings.azure_sql_connection_string:
            raise SystemExit("RELATIONAL_BACKEND=azure_sql needs AZURE_SQL_CONNECTION_STRING in .env")
        return SqlRelationalStore.azure_sql(settings.azure_sql_connection_string, settings.azure_sql_driver)
    return SqlRelationalStore.sqlite(settings.sqlite_path)


def _s(v) -> str | None:
    if v is None:
        return None
    return v.isoformat(sep=" ") if hasattr(v, "isoformat") else str(v)


def latest_batch(store: SqlRelationalStore, pipeline: str, batch_id: int | None) -> dict | None:
    sql = ("SELECT LoadBatchID, PipelineName, Status, StartedAt, CompletedAt, RowsRead, RowsWritten"
           " FROM LoadBatch WHERE PipelineName = ?")
    params: list = [pipeline]
    if batch_id is not None:
        sql += " AND LoadBatchID = ?"
        params.append(batch_id)
    rows = store._rows(sql + " ORDER BY LoadBatchID DESC", params)
    if not rows:
        return None
    r = rows[0]
    return {"id": int(r[0]), "pipeline": r[1], "status": (r[2] or "").strip(), "startedAt": _s(r[3]),
            "completedAt": _s(r[4]), "rowsRead": r[5], "rowsWritten": r[6]}


def changed_advisories(store: SqlRelationalStore, batch_id: int) -> list[dict]:
    rows = store._rows(
        "SELECT au.OsvId, au.Action, so.Name, sn.Name, au.NewModifiedAt, au.NewWithdrawnAt"
        " FROM AdvisoryAudit au"
        " LEFT JOIN Severity so ON so.SeverityID = au.OldSeverityID"
        " LEFT JOIN Severity sn ON sn.SeverityID = au.NewSeverityID"
        " WHERE au.LoadBatchID = ? ORDER BY au.AuditID", [batch_id])
    out: dict[str, dict] = {}
    for osv, action, old, new, modified, withdrawn in rows:
        out[osv] = {"osvId": osv, "action": (action or "").strip(), "oldSeverity": old, "newSeverity": new,
                    "modifiedAt": _s(modified), "withdrawnAt": _s(withdrawn)}
    return list(out.values())


def expected(store: SqlRelationalStore, osv: str, snapshot: str) -> dict | None:
    row = store._rows(
        "SELECT sv.Name, a.WithdrawnAt FROM Advisory a JOIN Severity sv ON sv.SeverityID = a.SeverityID"
        " WHERE a.OsvId = ?", [osv])
    if not row:
        return None
    fixes = store._rows(
        "SELECT p.Name, aav.FixedVersion FROM AdvisoryAffectedVersion aav"
        " JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID"
        " JOIN PackageVersion pv ON pv.PackageVersionID = aav.PackageVersionID"
        " JOIN Package p ON p.PackageID = pv.PackageID"
        " WHERE a.OsvId = ?", [osv])
    tools = store._rows(
        "SELECT DISTINCT ap_p.Name FROM AdvisoryAffectedVersion aav"
        " JOIN Advisory a ON a.AdvisoryID = aav.AdvisoryID"
        " JOIN ClosureMember cm ON cm.PackageVersionID = aav.PackageVersionID"
        " JOIN Snapshot s ON s.SnapshotID = cm.SnapshotID"
        " JOIN Application ap ON ap.ApplicationID = cm.ApplicationID"
        " JOIN Package ap_p ON ap_p.PackageID = ap.PackageID"
        " WHERE a.OsvId = ? AND s.Label = ?", [osv, snapshot])
    # Same grouping and order as the answer's fix lines: one line per (package, fixed version),
    # sorted by package then version; only the first FIX_SHOWN lines are shown.
    groups = sorted({(pkg, None if fixed is None else str(fixed)) for pkg, fixed in fixes},
                    key=lambda g: (g[0], _version_key(g[1] or "")))[:FIX_SHOWN]
    by_pkg: dict[str, set[str]] = {}
    for pkg, fixed in groups:
        if fixed:
            by_pkg.setdefault(pkg, set()).add(fixed)
    return {"severity": row[0][0], "withdrawn": row[0][1] is not None,
            "tools": sorted(r[0] for r in tools),
            "fixedVersions": {p: sorted(v) for p, v in sorted(by_pkg.items())}}


def _version_key(v: str):
    return [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", v)[:3]]


# ---------------------------------------------------------------- chatbot (HTTP)

def http(url: str, body: dict | None = None, timeout: float = 600) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"},
                                 method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def section(answer: str, osv: str, all_ids: list[str]) -> str:
    """The part of the answer about one advisory: from its bold header to the next one."""
    start = answer.find(f"**{osv}**")
    if start < 0:
        return ""
    end = len(answer)
    for other in all_ids:
        if other == osv:
            continue
        i = answer.find(f"**{other}**", start + 1)
        if 0 <= i < end:
            end = i
    return answer[start:end]


def check_one(osv: str, exp: dict, part: str) -> dict:
    problems = []
    if not part:
        problems.append("advisory not in the answer")
    # The severity sits on the advisory's header line: "**GHSA-...** <icon> HIGH, CVSS ...".
    header = part.split("\n", 1)[0]
    if exp["severity"] and not re.search(rf"\b{re.escape(exp['severity'].upper())}\b", header.upper()):
        problems.append(f"severity {exp['severity']} not shown (header: {header.strip()[:120]})")
    missing_tools = [t for t in exp["tools"] if f"{t}@" not in part]
    if missing_tools:
        problems.append("tools not shown: " + ", ".join(missing_tools))
    if not exp["tools"] and part and "No tool in the selected snapshot" not in part:
        problems.append("expected 'no tool affected', answer says otherwise")
    missing_fix = []
    for pkg, versions in exp["fixedVersions"].items():
        for v in versions:
            if f"**{v}**" not in part:
                missing_fix.append(f"{pkg} {v}")
    if missing_fix:
        problems.append("fixed versions not shown: " + ", ".join(missing_fix))
    return {"osvId": osv, "ok": not problems, "problems": problems}


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chatbot-url", default="http://127.0.0.1:8000")
    ap.add_argument("--pipeline", default="daily", help="LoadBatch.PipelineName to check")
    ap.add_argument("--batch", type=int, help="check this LoadBatchID instead of the newest one")
    ap.add_argument("--expect-today", action="store_true",
                    help="fail if the newest successful run did not finish today (UTC)")
    ap.add_argument("--wait-minutes", type=int, default=0,
                    help="keep looking for a successful run (every 5 minutes) for this long")
    ap.add_argument("--mode", default="structured", choices=["structured", "agent"],
                    help="structured = no language model, so the check is deterministic")
    ap.add_argument("--log-dir", default=str(ROOT / "logs"))
    args = ap.parse_args()

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    record: dict = {"checkedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "mode": args.mode,
                    "relational": settings.relational_backend}

    def finish(code: int, verdict: str, report: list[str]) -> int:
        record["verdict"] = verdict
        lines = [f"=== {record['checkedAt']}  {verdict}"] + report
        with open(log_dir / "freshness.log", "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n" + "JSON " + json.dumps(record, default=str) + "\n\n")
        print("\n".join(lines))
        print(f"\nLog: {log_dir / 'freshness.log'}")
        return code

    try:
        store = open_store()
        deadline = time.time() + args.wait_minutes * 60
        while True:
            batch = latest_batch(store, args.pipeline, args.batch)
            ok = bool(batch) and batch["status"].upper() in SUCCESS
            today = bool(batch) and (batch["completedAt"] or "")[:10] == now.strftime("%Y-%m-%d")
            if ok and (today or not args.expect_today):
                break
            if time.time() >= deadline:
                break
            print(f"no successful {args.pipeline} run yet ({batch and batch['status']}); waiting 5 minutes")
            time.sleep(300)
    except Exception as exc:  # e.g. SQL unreachable
        return finish(2, "ERROR", [f"could not read LoadBatch: {exc}"])

    record["batch"] = batch
    if not batch:
        return finish(2, "NO RUN", [f"no LoadBatch row with PipelineName='{args.pipeline}'"])
    head = (f"batch {batch['id']} ({batch['pipeline']}) status={batch['status']} "
            f"started={batch['startedAt']} completed={batch['completedAt']}")
    if batch["status"].upper() not in SUCCESS:
        return finish(2, "RUN NOT SUCCESSFUL", [head, "the daily run did not succeed; nothing to check"])
    if args.expect_today and not today:
        return finish(1, "STALE", [head, "the newest successful run did not finish today (UTC)"])

    try:
        health = http(args.chatbot_url.rstrip("/") + "/api/health", timeout=60)
    except (urllib.error.URLError, OSError) as exc:
        return finish(2, "CHATBOT DOWN", [head, f"cannot reach {args.chatbot_url}: {exc}"])
    snapshot = health["defaultSnapshot"]
    record["chatbot"] = {"defaultSnapshot": snapshot, "backends": health.get("backends"),
                         "metadataReloadedAt": health.get("metadataReloadedAt")}

    changes = changed_advisories(store, batch["id"])
    record["changedAdvisories"] = len(changes)
    report = [head, f"chatbot default snapshot: {snapshot}; backends: {health.get('backends')}",
              f"advisories changed in this run: {len(changes)}"]
    if not changes:
        return finish(0, "PASS (nothing changed)", report)

    checks, answers, skipped = [], [], []
    for c in changes:
        c["expected"] = expected(store, c["osvId"], snapshot)
        if c["expected"] is None:
            skipped.append(c["osvId"])  # audit row but no Advisory row (e.g. removed again)
    todo = [c for c in changes if c["expected"] is not None]
    for i in range(0, len(todo), GROUP):
        group = todo[i:i + GROUP]
        ids = [c["osvId"] for c in group]
        question = "What happened to these advisories that changed since the last run: " + ", ".join(ids) + "?"
        t = time.time()
        try:
            res = http(args.chatbot_url.rstrip("/") + "/api/chat",
                       {"message": question, "mode": args.mode, "snapshot": snapshot})
        except (urllib.error.URLError, OSError) as exc:
            return finish(2, "CHATBOT ERROR", report + [f"question failed: {exc}"])
        answer = res.get("answer", "")
        answers.append(f"## Q: {question}\n\n_{int((time.time() - t) * 1000)} ms, mode {res.get('mode')}_\n\n{answer}\n")
        for c in group:
            r = check_one(c["osvId"], c["expected"], section(answer, c["osvId"], ids))
            r.update({"action": c["action"], "severityChange": [c["oldSeverity"], c["newSeverity"]],
                      "expected": c["expected"]})
            checks.append(r)

    (log_dir / ("freshness-batch%d.md" % batch["id"])).write_text(
        f"# Freshness check, batch {batch['id']}, {record['checkedAt']}\n\n" + "\n".join(answers),
        encoding="utf-8")
    record["checks"] = checks
    record["skipped"] = skipped
    passed = sum(r["ok"] for r in checks)
    for r in checks:
        e = r["expected"]
        sev = e["severity"] if r["severityChange"][0] in (None, r["severityChange"][1]) \
            else f"{r['severityChange'][0]} -> {e['severity']}"
        tools = ", ".join(e["tools"]) or "none"
        fixes = "; ".join(f"{p} {', '.join(v)}" for p, v in e["fixedVersions"].items()) or "none"
        report.append(f"  [{'ok' if r['ok'] else 'FAIL'}] {r['osvId']} ({r['action']}) severity {sev}; "
                      f"tools: {tools}; fixed: {fixes}")
        for p in r["problems"]:
            report.append(f"        - {p}")
    if skipped:
        report.append("  skipped (no Advisory row): " + ", ".join(skipped))
    answers_file = log_dir / f"freshness-batch{batch['id']}.md"
    report.append(f"result: {passed}/{len(checks)} advisories answered with today's data; "
                  f"answers in {answers_file}")
    return finish(0 if passed == len(checks) else 1, "PASS" if passed == len(checks) else "FAIL", report)


if __name__ == "__main__":
    sys.exit(main())
