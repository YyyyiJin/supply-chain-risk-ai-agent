# Supply-Chain Risk AI Agent

An AI agent and Tableau dashboard for **software supply-chain risk intelligence** in the npm ecosystem.
Ask it about a security advisory and it works out which of 20 popular npm tools are exposed, through
which dependency path, whether a fix can be reached, and what to do next, with a source for every fact.

> **Team course project.** This was built as a group project (Group 4, *Software Supply-Chain Risk
> Intelligence*) for the NEU MSIS program.
>
> **My role (Jiang, [@YyyyiJin](https://github.com/YyyyiJin)):** I was responsible for the
> **AI agent / chatbot** ([`chatbot/`](chatbot/)) and the **Tableau dashboard** ([`tableau/`](tableau/)).
> The rest of the team project (architecture design, the Azure data platform and ingestion pipelines,
> and the written reports) was done together with my teammates; that code lives in the team's
> repository and is not included here.

![Agent answer](chatbot/docs/answer.png)

## What's in this repo

| Module | What it is | Docs |
|---|---|---|
| **AI agent** (`chatbot/`) | A tool-calling agent with a FastAPI web UI. The model decides which lookups to run (advisory impact, dependency paths, fix verdicts, snapshot comparisons, ...), reads the results and writes a grounded answer with its evidence. It is read-only: it queries and analyses, it never changes code or dependencies. Falls back to a rule-based router and structured answers when no model is available. Runs on a local Ollama model by default; Azure OpenAI, OpenAI and Anthropic are supported. Includes an evaluation suite (golden, paraphrase and held-out question sets). | [chatbot/README.md](chatbot/README.md), [DATA_INTERFACES.md](chatbot/DATA_INTERFACES.md), [EVAL.md](chatbot/EVAL.md) |
| **Tableau dashboard** (`tableau/`) | Packaged workbooks (`.twbx`) with 7 reports (staleness, concentration, severity over time, disclosure lead time, remediation lag, maintainer risk, new alerts) plus KPI tiles; the Gold-layer SQL views and extract builder behind them; and a daily data refresh job. | [tableau/README.md](tableau/README.md), [TABLEAU_GUIDE.md](tableau/TABLEAU_GUIDE.md), [api_refresh/README.md](tableau/api_refresh/README.md) |

Both modules read the same 19-table data model (`chatbot/data/scri.db`, built from the public npm
registry and the OSV npm archive). Each data store can be switched to Azure on its own (Azure SQL,
Cosmos DB for NoSQL, Cosmos DB for Gremlin). See [ARCHITECTURE_SUMMARY.md](ARCHITECTURE_SUMMARY.md).

## Quick start

### AI agent

```bash
cd chatbot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # optional; the defaults run offline on the included data
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000>. For model-written answers, install [Ollama](https://ollama.com) and pull
the model named in `.env`; without it the agent falls back to structured answers.

### Tableau

Open `tableau/sscri_dashboard.twbx` (local data) or `tableau/sscri_dashboard_azure.twbx` (Azure SQL
version) in Tableau Desktop; the packaged workbooks include their extracts. To rebuild the extracts:

```bash
cd tableau
pip install pandas tableauhyperapi     # tableauhyperapi is optional (CSV only without it)
python build_extracts.py --db ../chatbot/data/scri.db --out extracts
```

## Repository layout

```
├── ARCHITECTURE_SUMMARY.md   # architecture of the whole system
├── chatbot/                  # AI agent (my part)
│   ├── app/                  # FastAPI app: agent, tools, engine, data sources, web UI
│   ├── pipeline/             # offline build of scri.db from npm + OSV
│   ├── eval/                 # evaluation sets, runner and results
│   ├── data/                 # scri.db and document stores
│   └── tests/
└── tableau/                  # Tableau dashboard (my part)
    ├── *.twbx                # packaged workbooks
    ├── sql/                  # Gold-layer views (SQLite and T-SQL)
    ├── api_refresh/          # daily data refresh scripts
    ├── extracts/             # CSV + .hyper extracts
    └── tests/
```

## Notes

- No credentials are stored in this repo. Copy `chatbot/.env.example` to `.env` and fill in your own
  values to use Azure or a hosted model.
- The data comes from public npm and OSV sources and is a snapshot for coursework.
