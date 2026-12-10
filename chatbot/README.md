# Supply-Chain Risk Intelligence — chatbot

A web chatbot that answers *"what does this npm advisory mean for us?"* for the 20 seed applications of the
Group 4 design (vite, nuxt, next, express, jest, …): which tools are exposed, through which dependency path,
whether the fix can be reached, and where every fact came from. It is the GraphRAG chatbot (F9) of the P2
architecture design, built as a small web app so it can be embedded in a Tableau dashboard.

It runs today on **offline data** built from public sources (npm registry and the OSV npm archive) in the
same 19-table schema as the design's Azure SQL model. Each store can later be switched to Azure on its own;
see [DATA_INTERFACES.md](DATA_INTERFACES.md).

![Chat answer for the design's worked example](docs/answer.png)

---

## 1. Quick start

Requirements: Python 3.11+ (tested on 3.13). Node.js/npm are only needed to rebuild the data.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # optional; defaults work without it
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000>. The data (`data/scri.db`, `data/docs/`) is included, so nothing has to be
downloaded first.

The language model is a local **Ollama** model by default:

```bash
# install Ollama from https://ollama.com, then once:
ollama pull llama3.1:8b
ollama serve            # if it is not already running as a service
```

`GET /api/health` shows `"llmReachable": true` when the model is found. Without Ollama the chatbot still
works and returns structured answers (the page notes "model unavailable").

With Docker:

```bash
cp .env.example .env
docker compose up --build                     # chatbot only
docker compose --profile ollama up --build    # chatbot + a local Ollama model
docker compose exec ollama ollama pull llama3.1:8b   # once
# Ollama already running on your laptop? Set OLLAMA_BASE_URL_IN_DOCKER=http://host.docker.internal:11434 in .env
```

Run the tests: `pip install -r requirements-dev.txt && pytest`.

## 2. What you can ask

| Kind of question | Example | What the bot does |
|---|---|---|
| Advisory impact (F2, F9) | *My project uses vite 5.4.9. Does GHSA-67mh-4wv8-2f99 affect me?* (also CVE ids) | affected versions → tools above them → dependency paths → fix verdict, upgrade target, `npm ls` command |
| One tool | *Which advisories affect nuxt 3.13.2?* | every active advisory in that tool's tree, the most severe expanded with paths |
| One package | *Is lodash used by any tool in 36MO?* · *Does express use qs?* | who installs it and by which path, maintainers, last release, advisories |
| Search by meaning (F6) | *Any advisories about prototype pollution in our dependencies?* | hybrid search (vector + full text), ranked so advisories that reach a tool come first |
| Substitutes (F6) | *Is there a substitute for esbuild?* | similar packages, maintained ones first |
| Maintainer risk (F4) | *Which apps would break if maintainer ljharb disappeared?* · *maintainer risk* | packages of that person, tools above them; or widely used single-maintainer packages |
| Concentration (F4) | *Which packages do most apps rest on?* | versions ranked by number of tools above them |
| Alerts (F7) | *Show this week's alerts* | open alerts of the live week with their path |
| Overview (F3) | *Overview of exposure by snapshot* | the staleness curve as a table |

**Versions and snapshots.** A version in the question (`vite 5.4.9`, `vite@5.4.9`) selects the snapshot whose
tree has that version. A version that is not covered falls back to the closest covered one, and the answer
says so. Without a version the bot uses the live weekly snapshot (`DEFAULT_SNAPSHOT` changes that). The
**My tools** panel sets the user's tools once for the whole conversation (design suggestion "filter by the
user's tools").

**Fix verdicts** follow the design's four decisions:

| Verdict | When |
|---|---|
| Upgrade ourselves | the fixed version satisfies the requirement range of the parent on the path, so refreshing the lockfile pulls it in; or the tool itself is affected |
| Wait for upstream | the parent's range excludes the fixed version (the esbuild case); the answer names the blocking parent and the lowest covered tool version that is no longer exposed |
| Replace / accept and monitor | no fixed version exists |

**Answers.** The bot first builds a structured Markdown answer from the retrieved evidence only. The language
model (local Ollama by default) then rewrites it in plain language, in the language of the question, using
only that evidence. If the model is unreachable, or `LLM_PROVIDER=none`, the structured answer is returned
instead. The **Sources** line (OSV records and snapshots) is always added by code, never by the
model. Each answer has an *evidence* button that shows the raw retrieved JSON.

## 3. Embedding in Tableau

The page sends `Content-Security-Policy: frame-ancestors …` (and no `X-Frame-Options`), so it can be shown
inside Tableau's **Web Page** object and in other dashboards you allow.

1. **Tableau Desktop:** add a *Web Page* object and enter `http://localhost:8000/?embed=1`. Desktop allows
   plain `http://localhost`.
2. **Tableau Cloud / Tableau Server:** the page must be served over **HTTPS** from an address your viewers can
   reach (for example Azure App Service, see section 6). Tableau Cloud blocks `http://` web objects. Add your
   Tableau host to `FRAME_ANCESTORS` if it is not under `*.tableau.com` / `*.online.tableau.com`
   (for example `FRAME_ANCESTORS="'self' https://tableau.mycompany.com"`).
3. **Drive it from a sheet (URL action).** Dashboard → Actions → Add Action → *Go to URL*, target the Web
   Page object, and build the URL from fields of the sheet, for example from the alerts sheet:

   ```
   https://<host>/?embed=1&app=<Application Name>&version=<App Version>&osv=<Osv Id>
   ```

   Clicking a mark reloads the chatbot, which asks the question and shows the answer.

### URL parameters

| Parameter | Meaning | Example |
|---|---|---|
| `q` | a free-text question; asked as is (takes precedence over the question built from `osv`/`app`) | `q=Which%20packages%20do%20most%20apps%20rest%20on%3F` |
| `osv` | an advisory id (GHSA, CVE, MAL) | `osv=GHSA-67mh-4wv8-2f99` |
| `app` | one of the 20 tools, npm name (URL-encode scoped names: `%40angular%2Fcli`) | `app=vite` |
| `version` | the tool's version; also added to *My tools* | `version=5.4.9` |
| `snapshot` | force a snapshot label | `snapshot=BASE` |
| `embed` | `1` = compact header for small web objects | `embed=1` |
| `token` | the shared `ACCESS_TOKEN`, if you set one | `token=…` |

Without `q`, the question is built from the other parameters:

| Given | Question asked |
|---|---|
| `app` + `version` + `osv` | *My project uses {app} {version}. Does {osv} affect me?* |
| `osv` only | *What does {osv} mean for the tracked tools?* |
| `app` (+ `version`) | *Which advisories affect {app} {version}?* |

Tableau Desktop's web object may run in an embedded browser without internet access; the page uses no CDN
or external scripts, so it still works.

## 4. Language model

### Answer modes: agent, v1 rewrite, structured

The chatbot has three answer modes. Pick one in the page under **My tools ▾ → Answer**, with `?mode=` in the
URL, or with `"mode"` in the `/api/chat` request body.

| Mode | Who decides what to look up | Model calls per question | Notes |
|---|---|---|---|
| `agent` (default) | the language model, by calling tools | 2 to 6 | falls back to `structured` when it cannot give a grounded answer |
| `rewrite` (v1) | the rule-based parser (`parse.py`, 9 fixed intents) | 1 | the previous version: fixed lookups, then the model rewrites the answer |
| `structured` | the rule-based parser | 0 | no model; always shown first while the model works |

**How the agent works** (`app/chatbot/agent.py`, `app/chatbot/tools.py`):

1. The model gets the question, the user's tools and snapshot, the entities the parser found (as a hint) and
   11 tools. Each tool is one existing engine lookup, so the agent reads exactly the same data as v1:

   | Tool | Engine lookup | Stores used |
   |---|---|---|
   | `lookup_advisory` | advisory → affected versions → tools → paths → fix verdict | documents, relational, graph |
   | `app_exposure` | all advisories in one tool's tree | relational, graph |
   | `package_info` | maintainers, users, advisories of a package | relational, documents |
   | `dependency_paths` | graph walk from each tool's root down to a package | graph, relational |
   | `search_advisories` | hybrid search (vector + full text) | documents |
   | `find_alternatives` | maintained substitutes by semantic search | documents |
   | `maintainer_risk` | a maintainer's packages, or single-maintainer risk | relational |
   | `dependency_concentration` | most shared package versions | relational |
   | `weekly_alerts` | open alerts | relational |
   | `snapshot_overview` | exposure per snapshot | relational |
   | `list_tracked_tools` | the 20 tools, covered versions, snapshots | relational |

2. The model calls tools (several per round, up to `AGENT_MAX_STEPS` rounds) and reads each result as the
   structured Markdown answer for that lookup. Bad arguments (an unknown tool or package) come back as an
   error message so the model can try again.
3. The model writes the answer. Code then checks that every advisory id and every `x.y.z` version in it
   appears in a tool result or in the user's own words. If not, the model gets one chance to rewrite it.
4. Code appends the **Sources** section from the tools' evidence, never the model.

The agent falls back to the `structured` answer (the page says "agent fell back to fixed lookups", and
the response has `agentFallback` with the reason) when the model is not configured or unreachable, takes
longer than `AGENT_TIME_BUDGET`, answers without calling a tool, or still names ids or versions that no
tool returned.

The response of an agent answer has `"intent": "agent"`, `toolCalls` (tool, arguments, ok, ms) and
`evidence.steps` (each tool result); the page shows the tool chain under the answer and in **evidence**.

**Which local model:** the agent calls the model several times per question, so speed matters more than in
v1. It needs a model with tool calling (`ollama show <model>` lists `tools`). The always-thinking
`qwen3:4b` works but takes about 1 to 3.5 minutes per question on an M2 laptop; a non-thinking model such
as `qwen3:4b-instruct` or `llama3.1:8b` is much faster. Small models sometimes add facts from memory;
the grounding check above catches invented ids and versions, but read the answer next to the **evidence**.

| Setting | Default | Meaning |
|---|---|---|
| `AGENT_MAX_STEPS` | 4 | rounds of tool calls before the model must answer |
| `AGENT_RESULT_CHARS` | 6000 | characters of each tool result sent to the model |
| `AGENT_TIME_BUDGET` | 300 | seconds before falling back to the structured answer |
| `OLLAMA_THINK` | false | Ollama's `think` flag for the agent; empty = not sent |

The previous version of `app/`, `tests/` and this README is kept unchanged in `backup_v1/` for comparison.

### Providers

Set `LLM_PROVIDER` in `.env`:

| Provider | Variables | Notes |
|---|---|---|
| `ollama` (default) | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` (default `llama3.1:8b`) | the design's default; local and free |
| `azure_openai` | `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_VERSION` | the target when the project moves to Azure |
| `openai` | `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` | any OpenAI-compatible endpoint |
| `anthropic` | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Claude |
| `none` | – | structured answers only |

### Moving the model from Ollama to Azure OpenAI

No code change is needed; every place that uses a model is marked with a `MOVING TO AZURE` comment.

1. In the Azure portal, create an Azure OpenAI resource and deploy a chat model (for example `gpt-4o-mini`).
   Note the endpoint (`https://<resource>.openai.azure.com`), the **deployment name** and a key.
2. Set `LLM_PROVIDER=azure_openai`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`,
   `AZURE_OPENAI_API_KEY` (on App Service: application settings, with the key as a Key Vault reference).
3. Restart and check `GET /api/health` → `"llm": "azure_openai:<deployment>"`.

| Where the model is used | File | What changes for Azure |
|---|---|---|
| Provider settings | `app/config.py` | only the environment variables |
| Provider calls (`_ollama`, `_azure_openai`) | `app/chatbot/llm.py` | nothing; for a managed identity instead of a key, swap the `api-key` header for a bearer token (see the comment) |
| Agent: tool calling | `app/chatbot/llm.py` → `chat_tools()`, `_azure_openai_tools()`; `app/chatbot/agent.py` → `run_agent()` | nothing; deploy a model with function calling (gpt-4o-mini or larger); optionally raise `AGENT_MAX_STEPS` / `AGENT_RESULT_CHARS` |
| v1: write the answer | `app/chatbot/answer.py` → `compose_answer()` | nothing; optionally send more evidence to a larger model (`_trim` limit) |
| Translate non-English search questions (v1 and fallback) | `app/main.py` → `engine()` | nothing |
| Embedding model for vector search | `app/datasources/local_documents.py`; with Cosmos, `writers/embedding.py` (repo root) | Cosmos uses the lake's ONNX all-MiniLM-L6-v2, the same file the writer used |
| Docker | `docker-compose.yml` | drop the Ollama service / URL |

Keep keys in `.env` (local) or in App Service settings / Key Vault (Azure); never in code.

## 5. Data

### What is included

| | |
|---|---|
| Seed applications | the 20 pinned seeds of design section 2.2 |
| Snapshots | `BASE` (pinned seeds, resolved as of 2026-11-07, same date as Azure's BASE), `CUR` (2026-09-22), `6MO`, `12MO`, `18MO`, `24MO`, `36MO`, and the live weekly snapshot `W2026_44` (newest stable versions, resolved on build day) |
| Dependency trees | 160 closures (8 snapshots × 20 tools); BASE has 1,787 versions and 3,879 edges (the design measured 1,776 and 3,692 with deps.dev) |
| Advisories | 918 OSV records that name a package in any closure (42 withdrawn); 1,590 advisory-to-version pairs |
| Package metadata | 2,118 npm packages: description, licence, maintainers, publish times, deprecation, README excerpt |

The design's worked example reproduces: GHSA-67mh-4wv8-2f99 reaches `esbuild@0.21.5` under vite, nuxt and
storybook in BASE, and no range on those paths admits the fix 0.25.0 (checked by `tests/test_engine.py`).

### How it was built

`scripts/build_data.sh` rebuilds everything in about three minutes (Python, Node.js/npm and internet access
needed). It mirrors the design's bulk load (section 7) as one local Python process:

| Step | Module | Source | Output |
|---|---|---|---|
| Resolve closures | `pipeline/resolve_closures.py` | npm registry, via `npm install --package-lock-only --before=<snapshot date>` | `data/raw/closures/<snapshot>/<app>.json` |
| Package metadata | `pipeline/npm_meta.py` | `registry.npmjs.org/<package>` | `data/raw/npm/*.json.gz` |
| Advisories | `pipeline/osv_extract.py` | `osv-vulnerabilities.storage.googleapis.com/npm/all.zip` | `data/raw/osv/selected.jsonl` |
| Build stores | `pipeline/build_db.py` | the three above | `data/scri.db`, `data/docs/advisories.jsonl`, `data/docs/packages.jsonl` |

### Differences from the design, and why

| Design | Offline build | Reason |
|---|---|---|
| Closures from deps.dev | closures from npm's own resolver, with `--before` for dated snapshots | `api.deps.dev` was not reachable from the build environment. npm's lockfile is what a user installing the tool gets, so counts differ slightly from the 2 Oct baseline |
| OSV change feed + `api.osv.dev` | the full OSV npm archive | `api.osv.dev` was not reachable; the archive is the design's bulk-load source anyway |
| MiniLM 384-d vectors | TF-IDF vectors + BM25, merged by RRF | the model could not be downloaded; `EMBEDDING_PROVIDER=minilm` switches to MiniLM |
| Gremlin graph | `DependencyEdge` table + Python traversal | no graph database yet |
| Weekly snapshot created by the first weekly run | created by the build | so alerts and the chatbot have a live week from day one (review issue 1) |
| One LoadBatch for the bulk load | one LoadBatch per snapshot, plus one for advisories | review issue 2 |
| ExposureDaily from go-live | 365 days, reconstructed: an advisory counts from its `PublishedAt` | gives Tableau a staleness curve now; real daily rows replace it once a daily pipeline runs |
| Graph paths taken as returned | every path step checked against `ClosureMember` | review issue 5 |
| `Advisory.CvssScore` | computed from the CVSS v3 vector (v4-only records keep the vector, score NULL) | OSV publishes vectors, not scores |

## 6. Tables you need to provide

The chatbot and the Tableau module read the design's 19 tables (exact ERD names, see
`pipeline/schema.sql`) plus `DependencyEdge`. The offline build fills almost all of them from public data.
What is left for you:

### 6.1 Empty or missing today: you need to provide these

| Table / column | Why it is empty | Where to get it | Used by |
|---|---|---|---|
| **`DownloadStat`** (PackageID, WeekStart, Downloads) | `api.npmjs.org` was not reachable from the build environment | `https://api.npmjs.org/downloads/point/last-week/<package>` weekly per package (bulk: `/downloads/point/last-week/<p1>,<p2>,…` for unscoped names, up to 128) | Tableau (popularity in concentration / maintainer-risk views); `packages` documents (`downloads`). The chatbot works without it |
| **`Package.ScorecardScore`, `Package.ScorecardDate`** | no source in the design (review issue 4) | deps.dev projects endpoint `api.deps.dev/v3/projects/<github.com/owner/repo>` (OpenSSF Scorecard) | Tableau maintainer risk; `packages.scorecard`. Optional |
| **`PackageVersion.DependentCount`** | no source in the design (review issue 4) | deps.dev `…/versions/<v>:dependents` or drop the column | optional |

### 6.2 Filled offline: to be produced by your Azure pipelines in production

These are built now from public data. When you move to Azure, your bulk-load / daily / weekly pipelines must
produce them with the same columns. **Bold** = the chatbot needs it.

| Table | Rows now | Filled from | Chatbot uses it for | Tableau report |
|---|---|---|---|---|
| **Snapshot** | 8 | snapshot list; `IsLive` must be 1 for readable snapshots | snapshot choice, dates | all (time dimension) |
| **Application** | 20 | seed list | the 20 tools, categories | all |
| **Package** | 2,118 | npm registry | descriptions, last release | concentration, maintainer risk |
| **PackageVersion** | 6,193 | closures + npm publish times | version keys | all |
| **ClosureMember** | 21,630 | closures (SELF / DIRECT / INDIRECT) | who installs what, closure check of paths | staleness, concentration, remediation lag |
| **Advisory** | 918 | OSV | severity, CVSS, dates, withdrawn | severity over time, lead time |
| **Severity** | 5 | fixed list | severity names | severity over time |
| **AdvisoryAffectedVersion** | 1,590 | OSV ranges tested against stored versions | affected versions, fixed version, fix date | staleness, lead time, remediation lag |
| **AdvisoryCwe** | 1,168 | OSV `database_specific.cwe_ids` | CWE in answers | advisories by weakness |
| **Maintainer**, **PackageMaintainer** | 966 / 5,038 | npm `maintainers` (FirstSeenOn = LastSeenOn = build day) | maintainer questions | maintainer risk |
| **GraphMetric** | 13,572 | computed from DependencyEdge for every snapshot | concentration questions | concentration, maintainer risk |
| **Alert** | 18 | exposures in the live week, Status NEW, with DependencyPath | alert questions | new alerts |
| ExposureDaily | 2,920 | reconstructed (see section 5) | – | staleness curve |
| License | 31 | npm licence | – | optional |
| LoadBatch, Watermark, AdvisoryAudit | 9 / 1 / 918 | the offline build's own run log | – | pipeline monitoring |
| **DependencyEdge** *(extra, not in the 19)* | 28,995 | closures, merged per snapshot, with `Requirement` | dependency paths and fix verdicts (local graph) | concentration (via GraphMetric) |

In Azure, `DependencyEdge` is replaced by the Gremlin `DEPENDS_ON_<S>` edges, which must carry the
`requirement` property: without it the bot cannot tell "upgrade ourselves" from "wait for upstream".

### 6.3 Document containers

`data/docs/advisories.jsonl` and `data/docs/packages.jsonl` are the contents of the two Cosmos DB containers
(without the `embedding` property). Field lists are in [DATA_INTERFACES.md](DATA_INTERFACES.md#2-documentstore--cosmos-db-for-nosql).

## 7. Deploying with HTTPS (for Tableau Cloud / Server)

One straightforward option is Azure App Service for Containers:

```bash
az acr build -r <registry> -t scri-chatbot:1 .
az webapp create -g <rg> -p <plan> -n <app-name> -i <registry>.azurecr.io/scri-chatbot:1
az webapp config appsettings set -g <rg> -n <app-name> --settings WEBSITES_PORT=8000 LLM_PROVIDER=azure_openai \
  AZURE_OPENAI_ENDPOINT=… AZURE_OPENAI_DEPLOYMENT=… AZURE_OPENAI_API_KEY=@Microsoft.KeyVault(SecretUri=…) \
  FRAME_ANCESTORS="'self' https://*.online.tableau.com"
```

App Service provides `https://<app-name>.azurewebsites.net`, which you then use as the Tableau web object URL.
Anything that serves the container over HTTPS works the same way. If the page should not be public, set
`ACCESS_TOKEN` and add `&token=…` to the Tableau URL, or put the app behind App Service authentication.

## 8. Project layout

```
app/
  main.py                 FastAPI: /api/chat, /api/meta, /api/health, static UI, frame/CORS headers
  config.py               all settings (environment variables / .env)
  semver.py               npm ranges and OSV range evaluation
  chatbot/
    agent.py              agent mode: tool-calling loop, grounding check, fallback
    tools.py              the 11 tools the agent can call (one engine lookup each)
    parse.py              question → advisory ids, tools, versions, packages, intent (v1 routing, agent hints)
    engine.py             steps 1–3: find advisories, walk the graph, add facts, fix verdicts
    answer.py             step 4: structured answer, LLM rewrite, sources
    llm.py                Ollama / Azure OpenAI / OpenAI / Anthropic over HTTPS, with tool calling
  datasources/
    base.py               the three interfaces (contracts)
    sql_relational.py     RelationalStore: SQLite now, Azure SQL via pyodbc
    local_documents.py    DocumentStore over data/docs (BM25 + TF-IDF/MiniLM, RRF)
    local_graph.py        GraphStore over DependencyEdge
    azure_stores.py       Cosmos DB for NoSQL (via writers/cosmos_search.py) and Gremlin
    factory.py            picks the implementation per store from settings
  static/                 the chat page (no external libraries)
pipeline/                 offline build: closures, npm metadata, OSV, SQLite + documents
data/                     scri.db, docs/*.jsonl (raw/ is created by the build, not shipped)
tests/                    semver, parser, worked example, every intent, every agent tool, agent fallback, API
backup_v1/                the previous version (fixed pipeline + rewrite only), kept for comparison
```

## 9. Limitations

- Results describe the typical tree of each tool version in a snapshot, not a user's project; the bot
  always gives the `npm ls` command to confirm with the user's own lockfile.
- Only the covered versions of each tool are known: the pinned seed, six dated points and the newest version.
  "Upgrade target" is the lowest *covered* safe version; versions in between were not resolved.
- Closures come from npm's resolver on Linux; optional platform packages (for example `@esbuild/*`) are
  included for every platform, as in a lockfile.
- In agent mode a small local model may pick the wrong tool or word an answer loosely; ids and versions are
  checked, other wording is not. Compare with the structured answer shown first, or switch to `rewrite`.
- The rule-based question parser recognises the 20 tools, package names, advisory ids and a set of keywords
  (English). Free-form questions it cannot classify go to semantic search.
- The data is a snapshot of the build day (2026-10-26). Rebuild with `scripts/build_data.sh` to refresh it.
