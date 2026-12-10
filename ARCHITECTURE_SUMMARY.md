# Architecture summary: Supply-Chain Risk Intelligence

Updated 2026-10-28. For details see `chatbot/README.md`, `chatbot/DATA_INTERFACES.md`, `tableau/README.md` and `tableau/TABLEAU_GUIDE.md`.

## 1. In one sentence

For 20 popular npm tools (vite, nuxt, next, express, jest, ...), the system answers *"what does this npm security advisory mean for us?"*: which tools are exposed, through which dependency path, whether the fix can be reached, what to do next, and where every fact came from. It has two modules:

| Module | Purpose | Location |
|---|---|---|
| **chatbot** | Web chatbot (GraphRAG + AI agent) that can be embedded in Tableau | `chatbot/` |
| **tableau** | Gold-layer views and Tableau extracts for the 7 reports | `tableau/` |

Both modules read the same database, `chatbot/data/scri.db`.

## 2. Overall architecture

```
 Public sources                    Offline build (pipeline/)              Local stores (data/)
 ──────────────                    ─────────────────────────              ────────────────────
 npm registry (resolution) ──► resolve_closures.py ─┐
 npm registry (metadata)   ──► npm_meta.py ─────────┼─► build_db.py ──►  scri.db (SQLite, 19 tables + DependencyEdge)
 OSV npm archive           ──► osv_extract.py ──────┘                    docs/advisories.jsonl (918 records)
                                                                         docs/packages.jsonl   (2,118 packages)
                                                                                │
              ┌─────────────────────────────────────────────────────────────────┼─────────────────────┐
              ▼                                                                 ▼                     ▼
  datasources/: three interfaces (each can move to Azure on its own)    tableau/build_extracts.py
   RelationalStore → SQLite             (later Azure SQL)                 Gold views → CSV + .hyper
   DocumentStore   → jsonl              (later Cosmos DB for NoSQL)               │
   GraphStore      → DependencyEdge     (later Cosmos DB for Gremlin)             ▼
              │                                                          Tableau: 7 reports + KPIs
              ▼
  engine.py: deterministic lookups (advisory impact, dependency paths, fix verdicts, ...)
              │
     ┌────────┴──────────┐
     ▼                   ▼
  agent.py + tools.py   parse.py (rule-based router, 9 intents)
  (model picks tools)   (fallback, and the v1 path)
     └────────┬──────────┘
              ▼
  answer.py: structured answer + sources (written by code)
              │
  main.py (FastAPI): /api/chat  /api/meta  /api/health
              │
  static/: web chat page (embeddable in a Tableau Web Page object)
              │
  llm.py: Ollama (local) / Azure OpenAI / OpenAI / Anthropic
```

## 3. Chatbot

### 3.1 Web UI (`app/static/`, no external libraries)
- Card layout: dark bubble for the user, light gray-blue bubble for the assistant, with YOU / ASSISTANT labels above each message.
- **You might ask**: two suggested questions pinned above the input box. They come from `latestUpdate` in `/api/meta`, built from the most severe new alert in the weekly snapshot; fixed examples are used when there are no alerts.
- **My tools ▾**: pick your tools and versions, the snapshot, and the answer mode (Agent / v1 / Structured).
- Under each answer: the mode, the tools called, the time taken, and an **evidence** button that shows the raw evidence.
- URL parameters (`?q=`, `?osv=`, `?app=`, `?version=`, `?snapshot=`, `?mode=`, `?embed=1`) let a Tableau URL action open the page with a question.
- The previous UI is kept in `app/static_backup_ui_v1/`.

### 3.2 Three answer modes (`mode` in `/api/chat`)

| Mode | Who decides what to look up | Model calls |
|---|---|---|
| `agent` (default) | the model, by calling 11 tools | 2 to 6 |
| `rewrite` (v1) | the rule-based parser `parse.py` | 1 (rewrites the structured answer in plain language) |
| `structured` | the rule-based parser | 0 (always shown first, instantly) |

### 3.3 Agent flow (`agent.py`, `tools.py`)
1. The model gets the question, the user's tools and snapshot, the entities the parser found (as a hint), and 11 tools: `lookup_advisory`, `app_exposure`, `package_info`, `dependency_paths`, `search_advisories`, `find_alternatives`, `maintainer_risk`, `dependency_concentration`, `weekly_alerts`, `snapshot_overview`, `list_tracked_tools`.
2. Each tool is one deterministic lookup in `engine.py`, over the same data that v1 uses.
3. The model can call tools for up to 4 rounds (`AGENT_MAX_STEPS`), then writes the answer.
4. **Grounding check**: every advisory id and x.y.z version in the answer must appear in a tool result or in the user's question. If not, the model gets one rewrite; if it still fails, the structured answer is used.
5. **Fallback**: if the model is unavailable, exceeds `AGENT_TIME_BUDGET` (300 s), answers without calling a tool, or invents facts, the rule-based path answers instead.
6. Sources (OSV links, snapshots) are always added by code, never by the model.

### 3.4 What the engine answers (`engine.py`)
Advisory impact (affected versions → tools → dependency paths → fix verdict: upgrade ourselves / wait for upstream / replace / accept and monitor → minimum safe upgrade → `npm ls` command to confirm), all advisories of one tool, one package, semantic search, substitute packages, maintainer risk, dependency concentration, this week's alerts, and an overview per snapshot.

## 4. Data

### 4.1 Stores (`chatbot/data/`)

| File | Contents | Design store |
|---|---|---|
| `scri.db` | the design's 19 tables (Advisory, AdvisoryAffectedVersion, Package, PackageVersion, Application, Snapshot, ClosureMember, Maintainer, Alert, GraphMetric, ExposureDaily, ...) plus `DependencyEdge` | Azure SQL |
| `DependencyEdge` table | 28,995 dependency edges with their version requirements; dependency paths and fix verdicts depend on it | Cosmos DB for Gremlin |
| `docs/advisories.jsonl` | 918 full advisory records, for hybrid search (BM25 + TF-IDF, merged with RRF) | Cosmos DB for NoSQL |
| `docs/packages.jsonl` | 2,118 packages: description, maintainers, publish times, README excerpt | Cosmos DB for NoSQL |

**Snapshots**: BASE (pinned seed versions, 2026-10-02), CUR, 6MO, 12MO, 18MO, 24MO and 36MO (dated look-backs), plus the weekly snapshot W2026_44. 20 tools × 8 snapshots = 160 dependency trees.

### 4.2 Sources and build (`scripts/build_data.sh`, about 3 minutes)

| Step | Code | Source |
|---|---|---|
| Resolve dependency trees | `pipeline/resolve_closures.py` | npm's own resolver (`npm install --package-lock-only --before=<date>`) |
| Package metadata | `pipeline/npm_meta.py` | registry.npmjs.org |
| Advisories | `pipeline/osv_extract.py` | the full OSV npm archive (osv-vulnerabilities.storage.googleapis.com/npm/all.zip) |
| Build the stores | `pipeline/build_db.py` | the three above; CVSS scores are computed from the vectors |

Differences from the design: dependency trees come from npm instead of deps.dev (deps.dev was not reachable at build time); vector search uses TF-IDF instead of MiniLM (switch with `EMBEDDING_PROVIDER=minilm`); the graph database is replaced by a table plus a Python traversal for now; the 365 days of ExposureDaily are reconstructed.

Still missing (all optional): `DownloadStat` (npm downloads; the API was not reachable at build time), `ScorecardScore` and `DependentCount`.

### 4.3 How often the data is updated
- The current data was **built once on 2026-10-26**. Nothing is scheduled.
- To refresh by hand: run `bash scripts/build_data.sh` in `chatbot/` (needs internet, Python and Node.js), then `python build_extracts.py` in `tableau/` to regenerate the extracts.
- After the move to Azure, the design's bulk-load, daily and weekly pipelines write to Azure SQL / Cosmos DB.

## 5. Tableau module (`tableau/`)
- `build_extracts.py` reads `scri.db` (from a temporary copy, so the original is never locked), applies the Gold views, and exports 12 star-schema tables (`fact_exposure`, `fact_closure_member`, `fact_exposure_daily`, `fact_alert`, `dim_*`, ...) and 8 check tables, as CSV and as `scri_tableau.hyper` / `scri_checks.hyper`.
- 7 reports: staleness curve, dependency concentration, severity over time, disclosure lead time, remediation lag, maintainer risk and new alerts, plus KPI tiles.
- `sql/gold_views_tsql.sql` holds the same views for Azure SQL; once on Azure, Tableau connects to Azure SQL directly.
- `TABLEAU_GUIDE.md` gives every report's formulas and the numbers you should see.
- The chat page can be embedded with a Tableau Web Page object (CSP frame-ancestors already allows *.tableau.com).

## 6. Language model

| Environment | Setting |
|---|---|
| Local Mac (now) | Ollama `qwen3:4b`: supports tool calling but always thinks first, so an agent answer takes about 1 to 3.5 minutes; `qwen3:4b-instruct` is recommended |
| Azure (later) | `LLM_PROVIDER=azure_openai` plus the four `AZURE_OPENAI_*` variables; deploy a model with function calling (e.g. gpt-4o-mini). No code change; every relevant place is marked with a `MOVING TO AZURE` comment |

## 7. Moving to Azure
1. **Model**: Azure OpenAI (environment variables only).
2. **Relational store**: `RELATIONAL_BACKEND=azure_sql`; the same SQL, connected through pyodbc.
3. **Document store**: `DOCUMENT_BACKEND=cosmos` (reference implementation, not yet run against live resources).
4. **Graph**: `GRAPH_BACKEND=gremlin` (reference implementation; edges must carry the `requirement` property, otherwise "upgrade ourselves" cannot be told apart from "wait for upstream").
5. **Hosting**: Docker image on Azure App Service, embedded in Tableau Cloud over HTTPS; `ACCESS_TOKEN` can restrict access.
6. **Tableau**: connect directly to the gold views in Azure SQL.

Each store can be switched on its own, for example Azure SQL first while documents and the graph stay local.

## 8. Running it locally
```bash
cd ~/Library/Mobile\ Documents/com~apple~CloudDocs/NEU-MSIS/project/chatbot\ for\ supply\ chain/chatbot
OLLAMA_MODEL=qwen3:4b .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Then open http://localhost:8000. Tests: `.venv/bin/python -m pytest -q tests` (21 tests).

## 9. Backups and comparison
- `chatbot/backup_v1/`: the code before the agent (fixed lookups + model rewrite).
- `chatbot/app/static_backup_ui_v1/`: the UI before the redesign.
- Switch Answer to v1 in the page to compare the old and new answers side by side.
