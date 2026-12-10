# Data interfaces

The chatbot reads data only through three interfaces, one per store in the design document. Each has a
**local implementation** (used now, over the offline files in `data/`) and an **Azure implementation** you
can switch to when the Azure stores exist. Nothing else in the code touches a database, so replacing a store
means configuring (or writing) one class.

| Interface | Design store | Local implementation (default) | Azure implementation | Switch with |
|---|---|---|---|---|
| `RelationalStore` | Azure SQL Database (19 tables) | `SqlRelationalStore.sqlite()` over `data/scri.db` | `SqlRelationalStore.azure_sql()` (same SQL, via pyodbc) | `RELATIONAL_BACKEND=azure_sql` |
| `DocumentStore` | Cosmos DB for NoSQL (`advisories`, `packages`) | `LocalDocumentStore` over `data/docs/*.jsonl` | `CosmosDocumentStore` | `DOCUMENT_BACKEND=cosmos` |
| `GraphStore` | Cosmos DB for Gremlin | `LocalGraphStore` over the `DependencyEdge` table | `GremlinGraphStore` | `GRAPH_BACKEND=gremlin` |

The contracts are in [`app/datasources/base.py`](app/datasources/base.py), the wiring in
[`app/datasources/factory.py`](app/datasources/factory.py). Each store can be switched on its own, so you
can move one at a time (for example Azure SQL first, while documents and the graph stay local).

> **Status of the Azure implementations.** `SqlRelationalStore` runs the same SQL on SQLite and Azure SQL.
> `CosmosDocumentStore` is a thin adapter over the team's `writers/cosmos_search.py`, which was checked against
> the live store (BASE, batch 17). `GremlinGraphStore` follows the design's edge labels. Run
> `scripts/check_azure_stores.py` (read-only) after switching to confirm all three on the live data.

Install the optional Azure packages with `pip install -r requirements-azure.txt`.

### Switching everything to Azure on a laptop

1. `pip install -r requirements-azure.txt` (pyodbc also needs Microsoft ODBC Driver 18:
   `brew install msodbcsql18` on a Mac).
2. In `.env`: `RELATIONAL_BACKEND=azure_sql`, `DOCUMENT_BACKEND=cosmos`, `GRAPH_BACKEND=gremlin` and the
   values in `.env.example` (keys from Key Vault `<your-key-vault>`; your IP must be on the SQL firewall).
3. `python scripts/check_azure_stores.py` (read-only), then `uvicorn app.main:app`.

For App Service, `scripts/switch_to_azure.sh` does the same from Cloud Shell. Snapshots and applications are
re-read every `METADATA_RELOAD_MINUTES` (default 30), or at once with `POST /api/reload`, so a new weekly
snapshot appears without a restart.

---

## Natural keys shared by all stores

Every method takes and returns the design's natural keys (design section 5.2):

| Key | Form | Example |
|---|---|---|
| packageKey | `npm:<name>` | `npm:esbuild` |
| versionKey | `npm:<name>@<version>` | `npm:esbuild@0.21.5` |
| osvId | as published | `GHSA-67mh-4wv8-2f99` |
| snapshot | `Snapshot.Label` | `BASE`, `CUR`, `6MO` … `36MO`, `W2026_44` |
| application | the seed's npm name | `vite`, `@angular/cli` |

Cosmos DB item ids and graph vertex ids are the first 32 hex characters of SHA-256 of the natural key.

---

## 1. RelationalStore → Azure SQL

**What it answers:** facts (severity, CVSS, dates, withdrawal, CWE), closure membership (which application
contains which version in which snapshot), report-style aggregates, alerts. Only snapshots with
`IsLive = 1` and advisories with `WithdrawnAt IS NULL` count as exposure.

### Methods

| Method | Returns | Tables read |
|---|---|---|
| `live_snapshots()` | label, type, as-of date of every live snapshot | Snapshot |
| `applications()` | the 20 seeds, category, root version per snapshot | Application, Package, ClosureMember (`Relation='SELF'`), PackageVersion, Snapshot |
| `advisory_facts(osv_ids)` | severity, CVSS score/vector, published/modified/withdrawn, CWE ids | Advisory, Severity, AdvisoryCwe |
| `find_advisory_ids(id)` | exact OsvId match | Advisory |
| `affected_versions(osv_ids)` | versionKey, FixedVersion, FixPublishedAt per affected version | AdvisoryAffectedVersion, Advisory, PackageVersion |
| `closure_hits(version_keys, snapshots)` | applications (and their root version) whose closure contains each version | ClosureMember, Snapshot, PackageVersion, Application, Package |
| `app_exposures(app, snapshot)` | every active advisory reaching one application's closure | ClosureMember, AdvisoryAffectedVersion, Advisory, … |
| `package_facts(package_keys)` | description, maintainers, first/last publish, repository | Package, PackageMaintainer, Maintainer |
| `package_versions(package_key)` | stored versions and publish times | PackageVersion |
| `packages_by_maintainer(user)`, `maintainer_names()` | maintainer lookups | Maintainer, PackageMaintainer |
| `concentration(snapshot, top)` | versions ranked by how many applications sit above them | GraphMetric |
| `snapshot_summary(snapshot)` | exposure counts by severity for one snapshot | ClosureMember, AdvisoryAffectedVersion, Advisory, Severity |
| `alerts(snapshot)` | alerts with status and DependencyPath | Alert, Advisory, Severity, Application, PackageVersion, Snapshot |
| `closure(app, snapshot)` | root versionKey and every versionKey of one closure (used to validate graph paths) | ClosureMember |
| `edges(snapshot)` | parent, child, requirement, type (**local graph only**) | DependencyEdge |

### Parameters for Azure SQL

| Variable | Value |
|---|---|
| `RELATIONAL_BACKEND` | `azure_sql` |
| `AZURE_SQL_CONNECTION_STRING` | `Driver={ODBC Driver 18 for SQL Server};Server=tcp:<server>.database.windows.net,1433;Database=<db>;Uid=<readonly_user>;Pwd=<password>;Encrypt=yes;TrustServerCertificate=no;` |

For Entra ID instead of a password, use `Authentication=ActiveDirectoryMsi` (managed identity on App
Service) or `ActiveDirectoryInteractive` (your laptop) in the connection string and drop `Uid`/`Pwd`.

What you need on the Azure side:

1. The 19 tables with the ERD's names and columns. `pipeline/schema.sql` is the SQLite version of exactly
   that schema; translate the types to T-SQL (`INTEGER PRIMARY KEY` → `INT IDENTITY PRIMARY KEY`,
   `BIT`/`DATETIME2`/`NVARCHAR` stay as they are).
2. A read-only login: `CREATE USER chatbot_ro WITH PASSWORD = '…'; ALTER ROLE db_datareader ADD MEMBER chatbot_ro;`
3. The Microsoft ODBC Driver 18 for SQL Server on the machine running the chatbot (`pyodbc` needs it).
4. The client IP (or App Service outbound IPs) allowed in the SQL server firewall.

The queries use only `?` parameters, ANSI joins and `ORDER BY`; there is no `LIMIT`/`TOP` (rows are
trimmed in Python), so the same file runs on both engines.

---

## 2. DocumentStore → Cosmos DB for NoSQL

**What it answers:** the advisory exactly as OSV published it, package metadata, alias lookup (CVE → GHSA),
advisories that name a package, and hybrid search (vector + full text, reciprocal rank fusion).

### Methods

| Method | Design query | Returns |
|---|---|---|
| `advisory(osv_id)` | Q1 one advisory by id | the advisory document |
| `package(package_key)` | Q3 one package by key | the package document |
| `advisories_for_alias(alias)` | – | osvIds whose id or `aliases[]` equals the alias |
| `advisories_for_package(name)` | Q5 advisories that name a package | osvIds whose `packages[]` contains the name |
| `search_advisories(text, top, packages)` | Q2 advisories by described impact | ranked hits (hybrid search) |
| `search_packages(text, top)` | Q4 a maintained substitute | ranked package documents (vector search) |

### Document shape

The local files `data/docs/advisories.jsonl` and `data/docs/packages.jsonl` hold one document per line in
the shape the Cosmos containers should have, so they can be bulk-imported as they are (add the
`embedding` property first):

- `advisories`: `id`, `osvId`, `aliases[]`, `summary`, `details`, `severity`, `cvssVector`, `cwe[]`,
  `packages[]`, `affected[]`, `published`, `modified`, `withdrawn`, `references[]`, `embeddingText`,
  `textHash`, `osv` (the full OSV record).
- `packages`: `id`, `packageKey`, `name`, `description`, `keywords[]`, `license`, `repository`,
  `maintainers[]`, `latestVersion`, `lastPublished`, `deprecatedLatest`, `scorecard`, `downloads`,
  `rawBlobPath`, `embeddingText`, `textHash`.

### Parameters for Cosmos DB

| Variable | Value |
|---|---|
| `DOCUMENT_BACKEND` | `cosmos` |
| `COSMOS_ENDPOINT` | `https://<your-cosmos-account>.documents.azure.com:443/` |
| `COSMOS_KEY` | Key Vault secret `cosmos-nosql-readonly-key` |
| `MODEL_ROOT` | laptop: folder holding `models/all-MiniLM-L6-v2/model.onnx` and `tokenizer.json` (copied from the lake) |
| `LAKE_URL` | Azure: the lake; the model is read from `raw/models/all-MiniLM-L6-v2/` (needs Storage Blob Data Reader) |

The database (`scrisk`), containers, ids and queries are fixed in `writers/cosmos_search.py`: hybrid search
runs on `searchText` (the full-text path), and questions are embedded with the same ONNX file that made the
stored vectors (`writers/embedding.py`). `writers/`, `loader/` and `shared/` sit at the repo root;
`factory.py` adds the repo root to `sys.path`, and `Dockerfile.azure` copies them in (build from the repo root).
`CosmosDocumentStore.advisory()` lifts `aliases`, `details` and the affected package names out of `osv`,
because `engine._facts` reads them at the top level. Package documents have `isUnmaintained` instead of
`deprecatedLatest`; the chatbot reports it as "flagged as unmaintained".

### Local search versus the design

The local store implements the same hybrid search with BM25 (full text) and, by default, TF-IDF vectors,
because the build environment could not download the MiniLM model. Set `EMBEDDING_PROVIDER=minilm` to use
`all-MiniLM-L6-v2` locally (needs `sentence-transformers` and access to Hugging Face).

---

## 3. GraphStore → Cosmos DB for Gremlin

**What it answers:** the dependency path from an application down to an affected version, and the
`requirement` range on every edge. The requirement is what decides whether the fix can be reached
("upgrade ourselves" versus "wait for upstream").

### Methods

| Method | Returns |
|---|---|
| `paths(application, snapshot, version_key, limit)` | up to `limit` shortest paths from the application's root version to `version_key`; each step carries the requirement its parent declared |
| `parents(version_key, snapshot)` | (parent versionKey, requirement) for every version that depends on it |

Paths must stay inside the application's own closure. Edges are merged across the closures of a
snapshot, so a raw traversal can pass through a version this application does not install (review issue
5). Both implementations therefore check every step against `RelationalStore.closure()`.

### Parameters for Gremlin

| Variable | Value |
|---|---|
| `GRAPH_BACKEND` | `gremlin` |
| `GREMLIN_ENDPOINT` | `wss://<account>.gremlin.cosmos.azure.com:443/` |
| `GREMLIN_KEY` | read-only key |
| `GREMLIN_DATABASE` / `GREMLIN_GRAPH` | default `scrisk` / `dependencies` |

The traversal expects the design's labels: vertex `application` with property `name`, vertex
`packageVersion` with property `versionKey`, edges `DEPENDS_ON_<S>` with property `requirement`, and the
stored reverse copies `DEPENDED_ON_BY_<S>` (with the same `requirement` property) and `ROOT_OF_<S>`.
If your team drops the reverse copies (design section 9), change the traversal to walk `inE('DEPENDS_ON_<S>')`.

### Local graph

`LocalGraphStore` reads the `DependencyEdge` table, which is **not one of the 19 tables**: it stands in for
the Gremlin edges while no graph database exists. If you move the relational store to Azure SQL before the
graph exists, either also create `DependencyEdge` there (same columns as in `pipeline/schema.sql`) or
switch `GRAPH_BACKEND=gremlin` at the same time.

---

## Which parts you can replace, and in what order

1. **Relational first.** Load the 19 tables into Azure SQL (your bulk-load pipeline, or import
   `data/scri.db` table by table), add `DependencyEdge` if the graph is not ready, and set
   `RELATIONAL_BACKEND=azure_sql`.
2. **Documents.** Create the two containers, import `data/docs/*.jsonl` with embeddings, set
   `DOCUMENT_BACKEND=cosmos`.
3. **Graph.** Load vertices and edges per snapshot, set `GRAPH_BACKEND=gremlin`.

After each switch, `GET /api/health` shows the active backends, and `pytest` (which checks the design's
worked example on esbuild) should still pass when pointed at the new store.

## Writing your own implementation

Implement the methods of the interface in `app/datasources/base.py` (they are `typing.Protocol`s, so no
base class is needed), then return your object from `build_stores()` in `factory.py`. The engine only
calls the methods listed above.
