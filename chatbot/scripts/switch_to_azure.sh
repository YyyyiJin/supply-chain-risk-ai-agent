#!/usr/bin/env bash
# Switch the deployed chatbot from the bundled offline data to the live Azure stores, all three at once:
#   relational -> Azure SQL (scrisk_reader), documents -> Cosmos DB for NoSQL (scrisk, read-only key,
#   writers/cosmos_search.py), graph -> Cosmos DB for Gremlin (scrisk / dependencies).
#
# Run in Azure Cloud Shell from the chatbot/ folder of a checkout of the team repo (writers/, loader/ and
# shared/ are packed from the repo root next to app/):
#   APP=scri-chatbot-yijin GREMLIN_ENDPOINT=wss://<account>.gremlin.cosmos.azure.com:443/ bash scripts/switch_to_azure.sh
# Secrets are read from Key Vault <your-key-vault> and passed straight into App Service settings; they are
# never printed. Override the secret names with SQL_SECRET / COSMOS_SECRET / GREMLIN_SECRET if they differ.
# The web app's managed identity needs Storage Blob Data Reader on the lake to read the ONNX model.
#
# To go back to the bundled data:
#   az webapp config appsettings set -g rg-group4-scrisk -n $APP --settings RELATIONAL_BACKEND=sqlite DOCUMENT_BACKEND=local GRAPH_BACKEND=local
set -euo pipefail

RG="${RG:-rg-group4-scrisk}"
APP="${APP:?set APP to the web app name, e.g. APP=scri-chatbot-yijin}"
KV="${KV:-<your-key-vault>}"
SERVER="${SERVER:-<your-sql-server>.database.windows.net}"
DATABASE="${DATABASE:-<your-database>}"
SQL_USER="${SQL_USER:-scrisk_reader}"
SQL_SECRET="${SQL_SECRET:-sql-readonly-connection}"
COSMOS_SECRET="${COSMOS_SECRET:-cosmos-nosql-readonly-key}"
GREMLIN_SECRET="${GREMLIN_SECRET:-}"
COSMOS_ENDPOINT="${COSMOS_ENDPOINT:-https://<your-cosmos-account>.documents.azure.com:443/}"
LAKE_URL="${LAKE_URL:-https://stg4scrisklake.blob.core.windows.net}"
GREMLIN_ENDPOINT="${GREMLIN_ENDPOINT:?set GREMLIN_ENDPOINT (the Cosmos DB for Gremlin endpoint, wss://...:443/)}"

cd "$(dirname "$0")/.."
REPO="$(cd .. && pwd)"
for d in writers loader shared; do
  [ -d "$REPO/$d" ] || { echo "missing $REPO/$d: run from chatbot/ inside the team repo"; exit 1; }
done

secret() { az keyvault secret show --vault-name "$KV" -n "$1" --query value -o tsv; }
# The secret is a connection string; take only its password and build the ODBC string pyodbc needs.
SQL_PASSWORD="$(secret "$SQL_SECRET" | python3 -c 'import sys,re; m=re.search(r"(?i)(?:^|;)\s*(?:password|pwd)\s*=\s*([^;]*)", sys.stdin.read()); print(m.group(1) if m else "")')"
[ -n "$SQL_PASSWORD" ] || { read -rsp "Password for $SQL_USER: " SQL_PASSWORD; echo; }
SQL_CONN="Driver={ODBC Driver 18 for SQL Server};Server=tcp:${SERVER},1433;Database=${DATABASE};Uid=${SQL_USER};Pwd=${SQL_PASSWORD};Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
COSMOS_KEY="$(secret "$COSMOS_SECRET")"
if [ -n "$GREMLIN_SECRET" ]; then GREMLIN_KEY="$(secret "$GREMLIN_SECRET")"
else read -rsp "Gremlin read-only key: " GREMLIN_KEY; echo; fi

echo "==> Packing app + writers/loader/shared with the Azure requirements"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/src"
cp -r app "$WORK/src/"
cp -r "$REPO/writers" "$REPO/loader" "$REPO/shared" "$WORK/src/"
{ cat requirements.txt; grep -v '^-r' requirements-azure.txt; } > "$WORK/src/requirements.txt"
(cd "$WORK/src" && zip -qr "$WORK/app.zip" . -x '*/__pycache__/*' '*.pyc' '*/test_*.py')

echo "==> Managed identity (reads the ONNX model from the lake)"
az webapp identity assign -g "$RG" -n "$APP" -o none

echo "==> App settings (values stay in App Service, not in code)"
az webapp config appsettings set -g "$RG" -n "$APP" -o none --settings \
  RELATIONAL_BACKEND=azure_sql "AZURE_SQL_CONNECTION_STRING=$SQL_CONN" \
  DOCUMENT_BACKEND=cosmos "COSMOS_ENDPOINT=$COSMOS_ENDPOINT" "COSMOS_KEY=$COSMOS_KEY" "LAKE_URL=$LAKE_URL" \
  GRAPH_BACKEND=gremlin "GREMLIN_ENDPOINT=$GREMLIN_ENDPOINT" "GREMLIN_KEY=$GREMLIN_KEY" \
  GREMLIN_DATABASE=scrisk GREMLIN_GRAPH=dependencies METADATA_RELOAD_MINUTES=30
unset SQL_PASSWORD SQL_CONN COSMOS_KEY GREMLIN_KEY

echo "==> Redeploying (a few minutes)"
az webapp deploy -g "$RG" -n "$APP" --src-path "$WORK/app.zip" --type zip

echo "==> Health check"
sleep 20
curl -s --max-time 120 "https://$APP.azurewebsites.net/api/health" || true
echo
echo "Expect backends azure_sql / cosmos / gremlin and the snapshot labels from Azure."
echo "If the page errors: az webapp log tail -g $RG -n $APP"
