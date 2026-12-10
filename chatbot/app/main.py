"""Web server: the chat API and the single-page chat UI.

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000

The page is designed to be embedded in a Tableau dashboard (Web Page object or
URL action). Query parameters that pre-fill and run a question:
    ?q=<free text>  ?osv=<id>  ?app=<name>  ?version=<x.y.z>  ?snapshot=<label>  ?embed=1
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.chatbot.agent import AgentFallback, run_agent
from app.chatbot.answer import compose_answer
from app.chatbot.engine import Engine
from app.chatbot.llm import LLM
from app.config import settings
from app.datasources.factory import build_stores

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("scri")
# The Cosmos SDK logs every request and response header at INFO (thousands of lines per question).
logging.getLogger("azure.cosmos._cosmos_http_logging_policy").setLevel(logging.WARNING)
STATIC = Path(__file__).parent / "static"

_state: dict = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine()  # load the data once at start-up, not on the first question
    # Load the language model in the background too, so the first agent answer is not slowed by it.
    asyncio.get_running_loop().run_in_executor(None, _state["llm"].warm_up)
    task = asyncio.create_task(_reload_loop()) if settings.metadata_reload_minutes > 0 else None
    yield
    if task:
        task.cancel()


async def _reload_loop():
    """Every METADATA_RELOAD_MINUTES: with the local Azure SQL copy, reopen it if the daily job
    replaced it, download a new copy only if it is stale (at most once a day), and re-read
    snapshots/applications only when the copy changed; without the copy, re-read them every time."""
    while True:
        await asyncio.sleep(settings.metadata_reload_minutes * 60)
        rel = engine().rel
        if hasattr(rel, "refresh"):
            try:
                result = await asyncio.to_thread(rel.refresh, False)
            except Exception:
                log.exception("local copy check failed")
                continue
            if not (result.get("reopened") or result.get("downloaded")):
                continue
        await asyncio.to_thread(reload_metadata)   # its refresh(force=False) is a no-op now


def clear_store_caches(e: Engine) -> None:
    for store in (e.docs, e.graph):
        if hasattr(store, "clear_cache"):
            try:
                store.clear_cache()   # the mirror document store re-reads its tables here
            except Exception:         # keep serving what it holds
                log.exception("could not refresh %s", type(store).__name__)


def store_cache_stats(e: Engine) -> dict:
    out = {}
    for store in (e.docs, e.graph):
        if hasattr(store, "cache_stats"):
            out.update(store.cache_stats())
    return out


def reload_metadata(force: bool = False) -> dict:
    """Local copy of Azure SQL first: reopen it if replaced, download only if stale (or if force)."""
    e = engine()
    before = [s.label for s in e.snapshots]
    mirror = None
    try:
        if hasattr(e.rel, "refresh"):
            mirror = e.rel.refresh(force=force)
        e.reload_metadata()
    except Exception:  # keep serving the previous metadata
        log.exception("metadata reload failed")
        return {"reloaded": False, "snapshots": before, "mirror": mirror}
    after = [s.label for s in e.snapshots]
    _state["reloaded_at"] = time.time()
    clear_store_caches(e)   # Cosmos documents and Gremlin paths: re-read them for the new day's data
    if after != before:
        log.info("snapshots changed: %s -> %s (default %s)", before, after, e.default_snapshot)
    return {"reloaded": True, "snapshots": after, "defaultSnapshot": e.default_snapshot, "mirror": mirror}


app = FastAPI(title="Supply-Chain Risk Intelligence chatbot", version="1.0.0", lifespan=lifespan)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins or ["*"], allow_methods=["GET", "POST"],
                   allow_headers=["*"])


@app.middleware("http")
async def embedding_headers(request: Request, call_next):
    """Allow the page inside Tableau's Web Page object (an iframe), and nowhere else unexpected.

    X-Frame-Options is deliberately not sent: it cannot list several origins,
    and CSP frame-ancestors supersedes it in every browser Tableau uses.
    """
    if settings.access_token and request.url.path.startswith("/api/") and request.url.path != "/api/health":
        token = request.headers.get("x-access-token") or request.query_params.get("token")
        if token != settings.access_token:
            return JSONResponse({"detail": "invalid or missing access token"}, status_code=401)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        f"frame-ancestors {settings.frame_ancestors}; default-src 'self'; img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


def engine() -> Engine:
    if "engine" not in _state:
        t = time.time()
        stores = build_stores(settings)
        _state["engine"] = Engine(stores, settings.default_snapshot)
        _state["llm"] = llm = LLM(settings)
        if llm.enabled:
            # Model call #2: translate non-English search questions into English keywords
            # (the advisory texts are English). MOVING TO AZURE: nothing to change; it uses
            # the same LLM_PROVIDER setting as the answers.
            _state["engine"].query_translator = lambda text: llm.chat(
                "Translate the user's question into a short English search query of security keywords. "
                "Reply with the query only.", [{"role": "user", "content": text}])
        _state["embedding"] = getattr(stores.documents, "embedding", "cosmos")
        _state["reloaded_at"] = time.time()
        log.info("data loaded in %.1fs (relational=%s documents=%s graph=%s llm=%s)", time.time() - t,
                 settings.relational_backend, settings.document_backend, settings.graph_backend,
                 _state["llm"].label)
    return _state["engine"]


class ChatTurn(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[ChatTurn] = Field(default_factory=list)
    # The user's tools: {"vite": "5.4.9", "nuxt": null}
    my_tools: dict[str, str | None] = Field(default_factory=dict)
    snapshot: str | None = None
    # agent      = the model picks which lookups to run (tool calling), with the pipeline as fallback
    # rewrite    = v1: the fixed pipeline, then the model rewrites the structured answer
    # structured = the fixed pipeline only, no model
    # Empty: "agent", or "structured" when use_llm is false (the v1 request shape).
    mode: str | None = Field(None, pattern="^(agent|rewrite|structured)$")
    use_llm: bool = True


@app.get("/api/health")
def health():
    e = engine()
    return {"status": "ok", "snapshots": [s.label for s in e.snapshots], "defaultSnapshot": e.default_snapshot,
            "llm": _state["llm"].label, "llmReachable": _state["llm"].reachable(),
            "embedding": _state["embedding"],
            "metadataReloadedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(_state["reloaded_at"])),
            # Read from the local file only: the health check never touches Azure SQL.
            "sqlMirrorDownloadedAt": e.rel.downloaded_at() if hasattr(e.rel, "downloaded_at") else None,
            "sqlMirrorSource": e.rel.source() if hasattr(e.rel, "source") else None,   # azure | seed:<file>
            "sqlMirrorOffline": getattr(e.rel, "offline", None),
            "caches": store_cache_stats(e),   # Cosmos advisories / Gremlin paths: size, hits, misses
            "backends": {"relational": settings.relational_backend, "documents": settings.document_backend,
                         "graph": settings.graph_backend}}


def _latest_update(e: Engine) -> dict:
    """One question about the newest data refresh (the default weekly snapshot) for the UI."""
    snap = next((x for x in e.snapshots if x.label == e.default_snapshot), None)
    try:
        alerts = e.rel.alerts(e.default_snapshot)  # sorted most severe first
    except Exception:  # never let this break the page
        log.exception("could not read alerts for the FAQ")
        alerts = []
    questions = []
    if alerts:
        top = alerts[0]
        app_ = e.apps.get(top["application"])
        version = app_.versions.get(e.default_snapshot) if app_ else None
        tool = f"{top['application']} {version}" if version else top["application"]
        questions.append(f"My project uses {tool}. Does {top['osvId']} affect me?")
    # The day the newest alert was created (the snapshot's asOfDate is only the week's date).
    latest = max((str(a.get("createdAt"))[:10] for a in alerts if a.get("createdAt")), default=None)
    return {"snapshot": e.default_snapshot, "asOfDate": snap.as_of_date if snap else None,
            "latestAlertDate": latest, "alertCount": len(alerts), "questions": questions}


@app.post("/api/reload")
def reload(force: bool = False):
    """Re-read snapshots and applications now (e.g. right after a weekly run). Uses the local copy of
    Azure SQL (reopened if the daily job replaced it); ?force=1 downloads a fresh copy from Azure."""
    return reload_metadata(force=force)


@app.get("/api/meta")
def meta():
    e = engine()
    return {
        "latestUpdate": _latest_update(e),
        "applications": [{"name": a.name, "category": a.category, "versions": a.versions} for a in e.apps.values()],
        "snapshots": [vars(s) for s in e.snapshots],
        "defaultSnapshot": e.default_snapshot,
        "llm": _state["llm"].label,
        "agentDeadline": settings.agent_deadline,   # > 0: seconds the UI waits for the agent before showing the rule answer (app.js)
        "examples": [
            "My project uses vite 5.4.9. Does GHSA-67mh-4wv8-2f99 affect me?",
            "Which advisories affect nuxt 3.13.2?",
            "Any advisories about prototype pollution in our dependencies?",
            "Is lodash used by any tool in 36MO, and can it be fixed?",
            "Which packages do most apps rest on?",
            "Which apps would break if maintainer ljharb disappeared?",
            "Show this week's alerts",
            "Overview of exposure by snapshot",
        ],
    }


@app.post("/api/chat")
def chat(req: ChatRequest):
    e = engine()
    t = time.time()
    mode = req.mode or ("agent" if req.use_llm else "structured")
    history = [h.model_dump() for h in req.history]
    fallback = None
    evidence = None
    if mode == "agent":
        # Off-topic questions (e.g. the weather) get the fixed "outside what this assistant covers"
        # answer without calling the model: same answer every time, no quota used (DECISIONS ADR-007 #15).
        try:
            evidence = e.answer_evidence(req.message, req.my_tools, req.snapshot)
        except Exception:  # the pipeline below retries and reports the error
            evidence = None
        if evidence and evidence.get("offTopic"):
            mode = "structured"
    if mode == "agent":
        try:
            result = run_agent(e, _state["llm"], settings, req.message, history, req.my_tools, req.snapshot)
            result["elapsedMs"] = int((time.time() - t) * 1000)
            return result
        except AgentFallback as exc:
            # Keep answering: the fixed pipeline below gives the structured answer.
            log.warning("agent fell back to the pipeline: %s", exc)
            fallback = str(exc)
        except Exception as exc:  # a bug in a tool must not take the chat down
            log.exception("agent failed")
            fallback = f"agent error: {exc}"
    try:
        if evidence is None:
            evidence = e.answer_evidence(req.message, req.my_tools, req.snapshot)
    except Exception as exc:  # keep the UI responsive; details go to the log
        log.exception("retrieval failed")
        raise HTTPException(500, f"retrieval failed: {exc}") from exc
    result = compose_answer(evidence, _state["llm"] if mode == "rewrite" else None, history,
                            {s.label: s.as_of_date for s in e.snapshots})
    result.update({"intent": evidence["intent"], "parsed": evidence["parsed"], "evidence": evidence,
                   "agentFallback": fallback, "elapsedMs": int((time.time() - t) * 1000)})
    return result


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
