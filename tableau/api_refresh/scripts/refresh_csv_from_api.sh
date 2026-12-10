#!/usr/bin/env bash
# Rebuild the Tableau CSV / .hyper extracts (tables/*.csv, checks/*.csv, scri_tableau.hyper,
# scri_checks.hyper) into OUT. Two sources:
#
#   SOURCE=api   (fallback, no Azure) straight from the public sources, no Azure:
#     1. resolve the dependency closures of the 20 seed tools for 8 snapshots (BASE, 36MO..CUR, this week)
#     2. fetch the npm documents and the OSV npm archive
#     3. build a local SQLite database (the 19 ERD tables + DependencyEdge)
#     4. export the Gold views
#     Needs Node.js 18+ with npm and internet. About 5 minutes.
#
#   SOURCE=azure (default) one short read of Azure SQL:
#     1. copy every dbo table into a local SQLite file (tableau/sync_azure_sql.py)
#     1b. add the Cosmos documents and Gremlin DEPENDS_ON edges to it (tableau/sync_azure_docs_graph.py;
#         SYNC_DOCS_GRAPH=0 to skip). Needs COSMOS_* and GREMLIN_* in ENV_FILE too.
#     2. export the Gold views from it, exactly as in step 4 above
#     Needs AZURE_SQL_CONNECTION_STRING in the environment or in the file named by ENV_FILE.
#
# Needs Python 3.11+. Usage (from this folder):   bash scripts/refresh_csv_from_api.sh
# Output goes to ./extracts next to the scripts folder (override with OUT=/some/path).
# New files are built in a temporary folder and copied into OUT only after every step succeeded,
# so a failed run leaves the CSVs Tableau reads untouched.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="${OUT:-$ROOT/extracts}"
WORK="${WORK:-$ROOT/.work}"          # raw downloads and the SQLite databases
VENV="${VENV:-$ROOT/.venv}"
SOURCE="${SOURCE:-azure}"
EVIDENCE="${EVIDENCE:-}"             # if set: save manifest + log excerpt + summary to $EVIDENCE/YYYY-MM-DD/

# Keep this run's output in a file too, for the evidence folder.
mkdir -p "$WORK"
RUNLOG="$WORK/last_run.log"
exec > >(tee "$RUNLOG") 2>&1
PREV_MANIFEST="$WORK/manifest_before_run.json"
# Non-fatal: iCloud may have evicted ("dataless") the old manifest, which a background job cannot read (EDEADLK).
rm -f "$PREV_MANIFEST"
if [ -f "$OUT/manifest.json" ]; then
  cp "$OUT/manifest.json" "$PREV_MANIFEST" 2>/dev/null || {
    echo "WARN: previous manifest unavailable (iCloud evicted?), evidence will show no Previous column"
    rm -f "$PREV_MANIFEST"; }
fi
save_evidence() {
  local rc=$?
  [ -n "$EVIDENCE" ] || return 0
  local st=ok; [ "$rc" -eq 0 ] || st=failed
  sleep 1   # let tee flush the last lines
  python3 "$HERE/write_evidence.py" --evidence "$EVIDENCE" --status "$st" --source "$SOURCE" \
    --log "$RUNLOG" --manifest "$OUT/manifest.json" --previous "$PREV_MANIFEST" \
    || echo "WARN: could not save evidence"
  return 0
}
trap save_evidence EXIT
echo "Source: $SOURCE  Output: $OUT"

# The newest Python may not have wheels yet for tableauhyperapi / pymssql, so prefer 3.11-3.13.
if [ ! -x "$VENV/bin/python" ]; then
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null; then PYBIN="$c"; break; fi
  done
  echo "Creating venv with $(command -v "$PYBIN") ($("$PYBIN" --version))"
  "$PYBIN" -m venv "$VENV"
  "$VENV/bin/pip" install -q --upgrade pip
  "$VENV/bin/pip" install -q httpx packaging
fi
PY="$VENV/bin/python"
# Optional packages: a missing .hyper writer only means CSV-only output (Tableau reads the CSVs).
"$PY" -c "import tableauhyperapi" 2>/dev/null || "$VENV/bin/pip" install -q tableauhyperapi \
  || echo "WARN: tableauhyperapi not available for this Python; writing CSV only"
HYPER_FLAG=""; "$PY" -c "import tableauhyperapi" 2>/dev/null || HYPER_FLAG="--no-hyper"

case "$SOURCE" in
  api)
    export SCRI_RAW_DIR="$WORK/raw" SCRI_DB_PATH="$WORK/scri.db" SCRI_DOCS_DIR="$WORK/docs"
    cd "$HERE/chatbot"
    "$PY" -m pipeline.resolve_closures --workers 4
    "$PY" -m pipeline.npm_meta --from-closures
    "$PY" -m pipeline.osv_extract
    "$PY" -m pipeline.build_db
    DB="$SCRI_DB_PATH"
    ;;
  azure)
    "$PY" -c "import pymssql" 2>/dev/null || "$VENV/bin/pip" install -q pymssql
    DB="$WORK/azure_scri.db"
    "$PY" "$HERE/tableau/sync_azure_sql.py" --out "$DB" ${ENV_FILE:+--env "$ENV_FILE"}
    # Same file: the Cosmos documents and the Gremlin dependency edges, so the chatbot answers from
    # this one copy (DOCUMENT_BACKEND=mirror, GRAPH_BACKEND=local). A failure here fails the run.
    if [ "${SYNC_DOCS_GRAPH:-1}" = 1 ]; then
      "$PY" -c "import azure.cosmos, gremlin_python" 2>/dev/null || "$VENV/bin/pip" install -q azure-cosmos gremlinpython
      "$PY" "$HERE/tableau/sync_azure_docs_graph.py" --db "$DB" ${ENV_FILE:+--env "$ENV_FILE"}
    fi
    ;;
  *) echo "Unknown SOURCE=$SOURCE (use api or azure)" >&2; exit 2 ;;
esac

STAGE="$WORK/extracts_new"
rm -rf "$STAGE"; mkdir -p "$STAGE"
"$PY" "$HERE/tableau/build_extracts.py" --db "$DB" --out "$STAGE" $HYPER_FLAG
# Single source (Azure): publish the SQLite copy the CSVs were just built from next to them
# (tableau/extracts/scri_azure.db). The local chatbot reads that file (SQL_MIRROR_PATH, SQL_MIRROR_OFFLINE=true),
# so Tableau and the chatbot always show the same copy, replaced together by the publish loop below.
if [ "$SOURCE" = azure ]; then
  cp "$DB" "$STAGE/scri_azure.db"
  COPY_AT="$("$PY" -c 'import sqlite3,sys; r=sqlite3.connect(sys.argv[1]).execute("SELECT value FROM _mirror_meta WHERE key=?", ("downloaded_at",)).fetchone(); print(r[0] if r else "?")' "$DB" 2>/dev/null || echo "?")"
fi
mkdir -p "$OUT"
# Remove each target before writing it: iCloud may have evicted ("dataless") the old file, and a
# background job can delete such a file but not overwrite it (EDEADLK, "Resource deadlock avoided").
( cd "$STAGE" && find . -type f ) | while IFS= read -r f; do
  mkdir -p "$OUT/$(dirname "$f")"; rm -f "$OUT/$f"; cp "$STAGE/$f" "$OUT/$f"
done
echo "Done: $OUT  (see manifest.json for row counts and build time)"
if [ "$SOURCE" = azure ]; then echo "Single source: $COPY_AT -> $OUT/scri_azure.db + Tableau CSVs (the chatbot reads that file)"; fi

# Optional freshness check (Azure source only): reopen the published copy in the running local chatbot,
# then ask it about the advisories the last daily pipeline run changed (chatbot/scripts/check_freshness.py).
# It reads the synced copy, not Azure. Its log goes to the evidence folder. A failure here never fails the run.
if [ "$SOURCE" = azure ] && [ -n "${FRESHNESS_SCRIPT:-}" ] && [ -f "$FRESHNESS_SCRIPT" ] && [ -f "$OUT/scri_azure.db" ]; then
  CHATBOT_URL="${CHATBOT_URL:-http://127.0.0.1:8000}"
  FDIR="${EVIDENCE:-$WORK}/$(date +%Y-%m-%d)"; mkdir -p "$FDIR"
  FSKIP="WARN: Freshness skipped (check did not run - script unreadable/iCloud evicted?)"
  # The chatbot's config calls load_dotenv() with no path, which opens chatbot/.env; that file is in iCloud and
  # may be evicted (EDEADLK). With ENV_FILE set, this launcher makes it load ENV_FILE instead.
  FLAUNCH='import dotenv, os, runpy, sys
real = dotenv.load_dotenv
dotenv.load_dotenv = lambda *a, **k: real(os.environ["ENV_FILE"])
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")'
  # Python runs an evicted ("dataless") script as an empty one and exits 0, so exit 0 alone is not a pass:
  # the script must be readable, and freshness.log must have grown during this run.
  flog_size() { if [ -f "$FDIR/freshness.log" ]; then wc -c <"$FDIR/freshness.log" | tr -d ' ' || true; else echo 0; fi; }
  if ! curl -fsS -m 120 -X POST "$CHATBOT_URL/api/reload" >/dev/null 2>&1; then
    echo "WARN: Freshness: skipped, the chatbot is not running at $CHATBOT_URL"
  elif ! head -c1 "$FRESHNESS_SCRIPT" >/dev/null 2>&1; then   # after the reload, so the chatbot still gets the new copy
    echo "$FSKIP"
  else
    frc=0; fbefore="$(flog_size)"
    ( cd "$(dirname "$FRESHNESS_SCRIPT")/.." && RELATIONAL_BACKEND=sqlite SCRI_DB_PATH="$OUT/scri_azure.db" \
        "${FRESHNESS_PY:-python3}" ${ENV_FILE:+-c "$FLAUNCH"} "$FRESHNESS_SCRIPT" --chatbot-url "$CHATBOT_URL" --log-dir "$FDIR" ) || frc=$?
    fafter="$(flog_size)"
    if [ "$frc" -eq 0 ] && [ "${fafter:-0}" -gt "${fbefore:-0}" ]; then echo "Freshness: PASS (log in $FDIR)"
    elif [ "$frc" -eq 0 ]; then echo "$FSKIP"
    else echo "WARN: Freshness: exit $frc (1 = a check failed, 2 = could not run); see $FDIR"; fi
  fi
fi
