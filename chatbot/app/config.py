"""Runtime settings, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    # ---- data backends: each store can be switched on its own
    relational_backend: str = _env("RELATIONAL_BACKEND", "azure_sql")   # sqlite | azure_sql
    document_backend: str = _env("DOCUMENT_BACKEND", "cosmos")          # local | cosmos | mirror (Cosmos copy in SQL_MIRROR_PATH)
    graph_backend: str = _env("GRAPH_BACKEND", "gremlin")               # local (DependencyEdge, incl. the daily Gremlin copy) | gremlin

    sqlite_path: str = _env("SCRI_DB_PATH", str(ROOT / "data" / "scri.db"))
    docs_dir: str = _env("SCRI_DOCS_DIR", str(ROOT / "data" / "docs"))
    embedding_provider: str = _env("EMBEDDING_PROVIDER", "tfidf")       # tfidf | minilm

    azure_sql_connection_string: str | None = _env("AZURE_SQL_CONNECTION_STRING")
    azure_sql_driver: str = _env("AZURE_SQL_DRIVER", "pyodbc")         # pyodbc | pymssql (Mac without ODBC)
    # Cosmos DB for NoSQL, read through writers/cosmos_search.py (database `scrisk` is fixed there).
    cosmos_endpoint: str | None = _env("COSMOS_ENDPOINT")
    cosmos_key: str | None = _env("COSMOS_KEY")                     # cosmos-nosql-readonly-key
    # Where the ONNX query-embedding model (raw/models/all-MiniLM-L6-v2/) is read from:
    # MODEL_ROOT = a local folder holding models/all-MiniLM-L6-v2/{model.onnx,tokenizer.json},
    # otherwise LAKE_URL = the lake (e.g. https://stg4scrisklake.blob.core.windows.net).
    model_root: str | None = _env("MODEL_ROOT")
    lake_url: str | None = _env("LAKE_URL")
    gremlin_endpoint: str | None = _env("GREMLIN_ENDPOINT")
    gremlin_key: str | None = _env("GREMLIN_KEY")
    gremlin_database: str = _env("GREMLIN_DATABASE", "scrisk")
    gremlin_graph: str = _env("GREMLIN_GRAPH", "dependencies")

    # Snapshot used when the question names no version. Empty = the live weekly snapshot.
    default_snapshot: str | None = _env("DEFAULT_SNAPSHOT")
    # Snapshots, applications and package names are cached in memory. 0 = read only at start-up and
    # on POST /api/reload. With Azure SQL a periodic re-read used to keep the serverless database
    # awake all day; with SQL_MIRROR on, a value > 0 only checks the local copy's date and downloads
    # at most once a day.
    metadata_reload_minutes: float = float(_env("METADATA_RELOAD_MINUTES", "0"))

    # ---- local copy of Azure SQL (only when RELATIONAL_BACKEND=azure_sql; see datasources/sql_mirror.py)
    # true = copy all tables into a local SQLite file once a day and answer every question from it.
    sql_mirror: bool = (_env("SQL_MIRROR", "true") or "").lower() in ("1", "true", "yes")
    sql_mirror_path: str = _env("SQL_MIRROR_PATH", str(ROOT / "data" / "cache" / "azure_mirror.db"))
    # A copy made before the latest HH:MM UTC is out of date, so this must be at or before the daily job's
    # run time in UTC all year. The Mac's job (tableau/api_refresh, 08:00 local = 16:00 UTC in PST, 15:00 UTC
    # in PDT) writes this file after reading Azure once; with 15:00 its copy counts as fresh for the whole
    # day. Only a restart/reload between 07:00 and 08:00 PST (copy older than today's 15:00 UTC) downloads.
    sql_mirror_refresh_utc: str = _env("SQL_MIRROR_REFRESH_UTC", "15:00")
    sql_mirror_skip_tables: str = _env("SQL_MIRROR_SKIP_TABLES", "")    # comma-separated, not copied
    # Ready-made copy used when there is nothing to download from (offline, or a failed first download).
    sql_mirror_seed: str = _env("SQL_MIRROR_SEED", str(
        ROOT / "data" / "seed" / "azure_seed.db" if (ROOT / "data" / "seed" / "azure_seed.db").exists()
        else ROOT / "data" / "scri.db"))
    # true = never connect to Azure SQL; serve the local copy, or the seed if there is none (e.g. while
    # Azure SQL is paused). Set back to false once Azure SQL is available.
    sql_mirror_offline: bool = (_env("SQL_MIRROR_OFFLINE", "false") or "").lower() in ("1", "true", "yes")

    # ---- language model
    # Default: a local Ollama model. If Ollama is not running, answers fall back to
    # the structured (no-model) answer, so the app still works.
    # MOVING TO AZURE: set LLM_PROVIDER=azure_openai and fill the four AZURE_OPENAI_*
    # settings below (in App Service settings or Key Vault, not in code). No code change
    # is needed; the Ollama settings are then ignored.
    llm_provider: str = _env("LLM_PROVIDER", "ollama")  # ollama | gemini | azure_openai | openai | anthropic | none
    # How long Ollama keeps the model in memory after a call (Ollama's own default is 5 minutes,
    # after which the next question waits ~30 s for the model to load again). -1 = until Ollama
    # stops. It cannot stop another program that uses a different Ollama model from evicting it.
    ollama_keep_alive: str | int = (lambda v: int(v) if v.lstrip("-").isdigit() else v)(_env("OLLAMA_KEEP_ALIVE", "60m"))
    llm_timeout: float = float(_env("LLM_TIMEOUT", "120"))  # local 8B models can be slow on a laptop
    llm_temperature: float = float(_env("LLM_TEMPERATURE", "0.1"))
    ollama_base_url: str = _env("OLLAMA_BASE_URL", "http://localhost:11434")
    # Context window. Ollama defaults to 4096 tokens; the agent's second call already uses ~3.4k, so a
    # follow-up question would be cut off silently. The warm-up uses the same value so the model is
    # not reloaded on the first question.
    ollama_num_ctx: int = int(_env("OLLAMA_NUM_CTX", "8192"))
    ollama_model: str = _env("OLLAMA_MODEL", "llama3.1:8b")
    # Sent as Ollama's "think" flag in agent calls: false asks thinking models (qwen3) not to
    # think; empty = do not send it. The always-thinking qwen3:4b ignores it.
    ollama_think: bool | None = {"true": True, "false": False}.get((_env("OLLAMA_THINK", "false") or "").lower())

    # ---- agent (the model picks which lookups to run; see app/chatbot/agent.py)
    # MOVING TO AZURE: larger Azure models can take more steps and longer tool results.
    agent_max_steps: int = int(_env("AGENT_MAX_STEPS", "4"))            # rounds of tool calls per question
    agent_result_chars: int = int(_env("AGENT_RESULT_CHARS", "6000"))   # characters of each tool result sent back
    agent_time_budget: float = float(_env("AGENT_TIME_BUDGET", "300"))  # seconds, then fall back to the pipeline
    # Web UI: seconds to wait for the agent before showing the rule answer; the agent keeps running and
    # its answer replaces the rule answer when it arrives. 0 = old flow (rule answer first). Not used by the eval.
    agent_deadline: float = float(_env("AGENT_DEADLINE", "0"))
    # MOVING TO AZURE: endpoint = https://<resource>.openai.azure.com, deployment = the
    # name you gave the model deployment in Azure AI Foundry (not the model name).
    azure_openai_endpoint: str | None = _env("AZURE_OPENAI_ENDPOINT")
    azure_openai_api_key: str | None = _env("AZURE_OPENAI_API_KEY")
    azure_openai_deployment: str | None = _env("AZURE_OPENAI_DEPLOYMENT")
    azure_openai_api_version: str = _env("AZURE_OPENAI_API_VERSION", "2024-10-21")
    openai_api_key: str | None = _env("OPENAI_API_KEY")
    openai_base_url: str = _env("OPENAI_BASE_URL", "https://api.openai.com/v1")
    openai_model: str = _env("OPENAI_MODEL", "gpt-4o-mini")
    anthropic_api_key: str | None = _env("ANTHROPIC_API_KEY")
    anthropic_model: str = _env("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    # Google Gemini through its OpenAI-compatible endpoint (key from Google AI Studio).
    # GEMINI_FALLBACK_MODELS (comma-separated) are tried in order when a model answers 404/429/5xx
    # or times out; when all fail, the agent falls back to the rule answer.
    # GEMINI_REASONING_EFFORT: empty = not sent (Gemini 3.x rejects "none"); a model that refuses
    # it is retried without it.
    gemini_api_key: str | None = _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY")
    gemini_model: str = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")
    gemini_fallback_models: str = _env("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash") or ""
    gemini_base_url: str = _env("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    gemini_reasoning_effort: str = _env("GEMINI_REASONING_EFFORT", "") or ""
    gemini_timeout: float = float(_env("GEMINI_TIMEOUT", "15"))   # seconds per call, then next model
    # Retries in place on 429/5xx (with backoff, max 5 s each). 0 = none: Gemini moves to the next model.
    llm_max_retries: int = int(_env("LLM_MAX_RETRIES", "0"))

    # ---- web / embedding in Tableau
    # Space-separated CSP frame-ancestors sources allowed to embed the page.
    frame_ancestors: str = _env(
        "FRAME_ANCESTORS",
        "'self' http://localhost:* http://127.0.0.1:* https://*.tableau.com https://*.online.tableau.com")
    cors_origins: str = _env("CORS_ORIGINS", "*")       # comma-separated, or *
    access_token: str | None = _env("ACCESS_TOKEN")     # optional shared token (?token= or header)


settings = Settings()
