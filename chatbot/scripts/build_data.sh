#!/usr/bin/env bash
# Rebuild the offline data from public sources (npm registry + OSV archive).
# Needs Python 3.11+, Node.js 18+ with npm, and internet access. Takes about 3 minutes.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python}

$PY -m pipeline.resolve_closures --workers 4   # data/raw/closures/<snapshot>/<app>.json
$PY -m pipeline.npm_meta --from-closures         # data/raw/npm/*.json.gz
$PY -m pipeline.osv_extract                      # data/raw/osv/all.zip -> selected.jsonl
$PY -m pipeline.build_db                         # data/scri.db + data/docs/*.jsonl
