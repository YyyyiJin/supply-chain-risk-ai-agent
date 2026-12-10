# api_refresh: daily Tableau data refresh on the Mac

Rebuilds the CSV / .hyper files in `tableau/extracts/` from the public sources
(npm registry + OSV): closures -> npm metadata -> OSV -> SQLite -> Gold views -> CSV.
Needs Python 3.11+, Node.js 18+ with npm, internet. About 5 minutes.

- Install the daily job (08:00 local time):  `bash tableau/api_refresh/schedule/install_daily.sh`
- Run it once now:  `launchctl kickstart gui/$(id -u)/com.sscri.refresh-csv`
- Log:  `~/.sscri/logs/refresh.log`; time of the last good run:  `~/.sscri/logs/last_success`
- Evidence: every run (ok or failed) writes `evidence/YYYY-MM-DD/` in the repo: `summary.md` (status, source, row counts vs. the previous run), `log_excerpt.txt`, and `manifest.json` (successful runs only).
- Freshness: with SOURCE=azure and the local chatbot running at 08:00, the job reloads the chatbot's copy and runs chatbot/scripts/check_freshness.py against it; the log goes to evidence/YYYY-MM-DD/freshness.log. Skipped (not failed) if the chatbot is not running.
- Remove:  `bash tableau/api_refresh/schedule/install_daily.sh --remove`
- Manual run without launchd:  `OUT=tableau/extracts bash tableau/api_refresh/scripts/refresh_csv_from_api.sh`

New files are built in a temp folder and copied into `tableau/extracts/` only when every step
succeeded, so a failed run leaves the old CSVs in place. Tableau reads the CSVs through a live
text connection: reopen the workbook or press F5 (Data > Refresh) to see the new data.

## Source: Azure SQL (default since Dec 1)

The job reads Azure SQL by default (`SOURCE=api` falls back to npm + OSV without Azure):
Azure SQL dbo tables -> `~/.sscri/work/azure_scri.db` (`scripts/tableau/sync_azure_sql.py`, one short
read, connection closed at once) -> the same `build_extracts.py` -> `tableau/extracts/`.
The connection string comes from `chatbot/.env` (`AZURE_SQL_CONNECTION_STRING`, needs `pymssql`).
Right after that, `scripts/tableau/sync_azure_docs_graph.py` adds the Cosmos documents (`DocAdvisory`,
`DocPackage`) and the Gremlin `DEPENDS_ON` edges (`DependencyEdge`) to the same file, so the local chatbot
answers from it alone (`DOCUMENT_BACKEND=mirror`, `GRAPH_BACKEND=local`). It needs `COSMOS_*` and
`GREMLIN_*` in the same `.env`; a failure fails the run. `SYNC_DOCS_GRAPH=0` skips it.
Test it once by hand first:
`SOURCE=azure ENV_FILE=chatbot/.env OUT=/tmp/extracts_test bash tableau/api_refresh/scripts/refresh_csv_from_api.sh`

Checked offline: copying the local scri.db through the sync code and exporting gives the same
CSVs as exporting scri.db directly (only the order inside comma-joined lists such as
"vite,launch-editor" can differ). Not yet run against the real Azure database.
`scripts/tableau/build_extracts_azure.py` (reads the `gold` views directly) stays as a fallback.
