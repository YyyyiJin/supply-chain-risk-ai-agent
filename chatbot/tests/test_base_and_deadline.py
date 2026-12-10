"""BASE next to the latest weekly snapshot, and the AGENT_DEADLINE fallback."""
import time
from dataclasses import replace

import pytest

from app.chatbot import llm as llm_mod
from app.chatbot.llm import LLM, LLMError, set_deadline
from app.chatbot.tools import ToolBox
from app.config import Settings


def test_app_exposure_reports_base_and_weekly(engine):
    if "BASE" not in engine.snapshot_by_label:
        pytest.skip("no BASE snapshot in this database")
    out = ToolBox(engine).call("app_exposure", {"app": "nuxt"})
    assert out["ok"] and "Pinned baseline snapshot BASE" in out["text"]
    assert f"Latest weekly snapshot {engine.default_snapshot}" in out["text"]
    assert "baseline" in out["evidence"]


def test_no_base_when_snapshot_or_version_given(engine):
    box = ToolBox(engine)
    assert "Pinned baseline" not in box.call("app_exposure", {"app": "nuxt", "snapshot": "CUR"})["text"]
    version = next(iter(engine.apps["nuxt"].versions.values()))
    assert "Pinned baseline" not in box.call("app_exposure", {"app": "nuxt", "version": version})["text"]
    assert "Pinned baseline" not in ToolBox(engine, snapshot="CUR").call(
        "search_advisories", {"query": "prototype pollution"})["text"]


def test_search_reports_base_and_weekly(engine):
    if "BASE" not in engine.snapshot_by_label:
        pytest.skip("no BASE snapshot in this database")
    assert "Pinned baseline snapshot BASE" in ToolBox(engine).call(
        "search_advisories", {"query": "prototype pollution"})["text"]


def test_deadline_stops_model_calls(monkeypatch):
    monkeypatch.setattr(llm_mod.httpx, "post", lambda *a, **k: pytest.fail("no request after the deadline"))
    m = LLM(Settings(llm_provider="gemini", gemini_api_key="k", gemini_fallback_models=""))
    set_deadline(time.time() - 1)
    try:
        with pytest.raises(LLMError, match="deadline"):
            m.chat("s", [{"role": "user", "content": "q"}])
    finally:
        set_deadline(None)


def test_meta_reports_agent_deadline(engine, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main, "settings", replace(main.settings, agent_deadline=5))
    with TestClient(main.app) as client:
        assert client.get("/api/meta").json()["agentDeadline"] == 5


def test_off_topic_skips_the_agent(engine, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main, "run_agent", lambda *a, **k: pytest.fail("the agent must not run"))
    with TestClient(main.app) as client:
        res = client.post("/api/chat", json={"message": "What's the weather in Boston today?", "mode": "agent"}).json()
    assert "outside what this assistant covers" in res["answer"] and res["agentFallback"] is None
