#!/usr/bin/env python3
"""Save evidence of one refresh run to <evidence>/<YYYY-MM-DD>/ (called by refresh_csv_from_api.sh).

Writes, overwriting an earlier run of the same day:
  manifest.json     copy of the manifest the run wrote (only when the run succeeded)
  log_excerpt.txt   source, per-table sync row counts, result lines, and the last 25 log lines
  summary.md        status, source, build time, and row counts against the previous run
Uses only the standard library.
"""
import argparse
import datetime as dt
import json
import re
import shutil
from pathlib import Path

KEEP = re.compile(r"^(Source:|Freshness:|WARN: Freshness|  \w+: \d+ rows|Azure SQL ->|Cosmos \(|Cosmos/Gremlin export failed|  edges \w+: \d+ rows|Chatbot copy updated|Single source:|Done:|WARN|ERROR|Error|"
                  r"Traceback|\w*Error|=== )")


def load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence", type=Path, required=True)
    ap.add_argument("--status", choices=["ok", "failed"], required=True)
    ap.add_argument("--source", default="?")
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, help="manifest.json written by this run")
    ap.add_argument("--previous", type=Path, help="manifest.json from before this run")
    a = ap.parse_args()

    now = dt.datetime.now().astimezone()
    day = a.evidence / now.strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)

    lines = a.log.read_text(encoding="utf-8", errors="replace").splitlines() if a.log.exists() else []
    picked = [l for l in lines if KEEP.match(l)]
    # Unlink before each write: iCloud may have evicted ("dataless") an earlier file of the same day,
    # which a background job can delete but not overwrite (EDEADLK).
    (day / "log_excerpt.txt").unlink(missing_ok=True)
    (day / "log_excerpt.txt").write_text(
        f"run finished {now.isoformat(timespec='seconds')}  status={a.status}  source={a.source}\n\n"
        + "\n".join(picked) + "\n\n--- last 25 lines ---\n" + "\n".join(lines[-25:]) + "\n", encoding="utf-8")

    new = load(a.manifest) if (a.status == "ok" and a.manifest) else {}
    old = load(a.previous) if a.previous else {}
    if new:
        (day / "manifest.json").unlink(missing_ok=True)
        shutil.copyfile(a.manifest, day / "manifest.json")

    out = [f"# Tableau refresh {now:%Y-%m-%d}", "",
           f"- Status: **{a.status}**",
           f"- Source: {a.source}",
           f"- Finished: {now.isoformat(timespec='seconds')}"]
    if new:
        out.append(f"- Built at: {new.get('builtAt', '?')} (previous: {old.get('builtAt', 'none')})")
        if new.get("warnings"):
            out.append(f"- Warnings: {'; '.join(map(str, new['warnings']))}")
        nc, oc = new.get("rowCounts", {}), old.get("rowCounts", {})
        out += ["", "| Table | Previous | Now | Change |", "|---|---:|---:|---:|"]
        for t in sorted(set(nc) | set(oc)):
            o, n = oc.get(t), nc.get(t)
            ch = "" if o is None or n is None else f"{n - o:+d}"
            out.append(f"| {t} | {'' if o is None else o} | {'' if n is None else n} | {ch} |")
    else:
        out += ["", "The run failed, so tableau/extracts was left unchanged. See log_excerpt.txt."]
    (day / "summary.md").unlink(missing_ok=True)
    (day / "summary.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Evidence saved: {day}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
