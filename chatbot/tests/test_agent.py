"""Agent mode: every tool runs, the loop is grounded, and failures fall back to the pipeline."""
import pytest

from app.chatbot.agent import AgentFallback, run_agent
from app.chatbot.llm import LLM, AssistantTurn, LLMError, ToolCall
from app.chatbot.tools import TOOL_INTENTS, TOOL_SPECS, ToolBox
from app.config import Settings

ESBUILD = "GHSA-67mh-4wv8-2f99"
SETTINGS = Settings(llm_provider="ollama")


def test_specs_match_intents():
    assert [t["name"] for t in TOOL_SPECS] == list(TOOL_INTENTS)


def test_every_tool_runs(engine):
    box = ToolBox(engine)
    calls = {
        "lookup_advisory": {"advisory_ids": [ESBUILD], "apps": ["vite@5.4.9"]},
        "app_exposure": {"app": "nuxt", "version": "3.13.2"},
        "package_info": {"package": "lodash", "snapshot": "36MO"},
        "dependency_paths": {"package": "esbuild", "apps": ["vite@5.4.9"]},
        "search_advisories": {"query": "prototype pollution"},
        "find_alternatives": {"package": "esbuild"},
        "maintainer_risk": {"maintainer": "ljharb"},
        "dependency_concentration": {},
        "weekly_alerts": {},
        "snapshot_overview": {},
        "list_tracked_tools": {},
    }
    assert set(calls) == set(TOOL_INTENTS)
    for name, args in calls.items():
        out = box.call(name, args)
        assert out["ok"], (name, out["text"])
        assert out["evidence"]["intent"] == TOOL_INTENTS[name] and out["text"].strip()
    paths = box.call("dependency_paths", calls["dependency_paths"])["text"]
    assert "vite@5.4.9 → esbuild@0.21.5" in paths


def test_bad_arguments_go_back_to_the_model(engine):
    box = ToolBox(engine)
    assert not box.call("app_exposure", {"app": "not-a-tool"})["ok"]
    assert not box.call("lookup_advisory", {"advisory_ids": ["hello"]})["ok"]
    assert not box.call("package_info", {"package": "no-such-package-xyz"})["ok"]
    assert box.call("app_exposure", {"app": "nextjs"})["evidence"]["parsed"]["apps"] == {"next": None}


def scripted(*turns):
    """A fake model that replays the given turns."""
    llm = LLM(SETTINGS)
    queue = list(turns)
    seen = []

    def chat_tools(system, messages, tools):
        seen.append([dict(m) for m in messages])
        turn = queue.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn
    llm.chat_tools = chat_tools
    return llm, seen


def test_agent_loop_grounded(engine):
    llm, seen = scripted(
        AssistantTurn("", [ToolCall("c1", "lookup_advisory", {"advisory_ids": [ESBUILD], "apps": ["vite@5.4.9"]})]),
        AssistantTurn("", [ToolCall("c2", "dependency_paths", {"package": "esbuild", "apps": ["vite@5.4.9"]})]),
        AssistantTurn(f"Yes. vite 5.4.9 installs esbuild@0.21.5, affected by {ESBUILD}. Run `npm ls esbuild`."),
    )
    out = run_agent(engine, llm, SETTINGS, f"Does {ESBUILD} affect vite 5.4.9?")
    assert out["mode"].startswith("agent:") and [c["tool"] for c in out["toolCalls"]] == [
        "lookup_advisory", "dependency_paths"]
    assert f"https://osv.dev/vulnerability/{ESBUILD}" in out["answer"]  # sources appended by code
    tool_msgs = [m for m in seen[-1] if m["role"] == "tool"]
    assert "esbuild@0.21.5" in tool_msgs[0]["content"]


def test_agent_uses_my_tools(engine):
    llm, _ = scripted(AssistantTurn("", [ToolCall("c1", "lookup_advisory", {"advisory_ids": [ESBUILD]})]),
                      AssistantTurn("Yes."))
    out = run_agent(engine, llm, SETTINGS, f"Does {ESBUILD} affect me?", my_tools={"vite": "5.4.9"})
    assert out["evidence"]["steps"][0]["evidence"]["parsed"]["apps"] == {"vite": "5.4.9"}


@pytest.mark.parametrize("turns, reason", [
    ([AssistantTurn("Yes, it is affected."), AssistantTurn("Yes, it is.")], "without looking anything up"),
    ([AssistantTurn("", [ToolCall("c1", "lookup_advisory", {"advisory_ids": [ESBUILD]})]),
      AssistantTurn("Also see GHSA-2c3f-4g5h-6j7m."), AssistantTurn("See GHSA-2c3f-4g5h-6j7m.")],
     "GHSA-2c3f-4g5h-6j7m"),
    ([LLMError("connection refused")], "connection refused"),
])
def test_agent_falls_back(engine, turns, reason):
    llm, _ = scripted(*turns)
    with pytest.raises(AgentFallback, match=reason):
        run_agent(engine, llm, SETTINGS, f"Does {ESBUILD} affect vite 5.4.9?")


def test_agent_corrects_invented_versions(engine):
    lookup = AssistantTurn("", [ToolCall("c1", "lookup_advisory", {"advisory_ids": [ESBUILD], "apps": ["vite@5.4.9"]})])
    llm, seen = scripted(lookup, AssistantTurn("Upgrade esbuild to 0.99.17."), AssistantTurn("Upgrade esbuild to 0.25.0."))
    out = run_agent(engine, llm, SETTINGS, f"Does {ESBUILD} affect vite 5.4.9?")
    assert out["answer"].startswith("Upgrade esbuild to 0.25.0.") and "0.99.17" in seen[-1][-1]["content"]


def test_agent_step_limit_forces_an_answer(engine):
    call = AssistantTurn("", [ToolCall("c", "snapshot_overview", {})])
    llm, seen = scripted(*([call] * SETTINGS.agent_max_steps), AssistantTurn("Exposure grows with age."))
    out = run_agent(engine, llm, SETTINGS, "overview")
    assert len(out["toolCalls"]) == SETTINGS.agent_max_steps
    assert seen[-1][-1]["role"] == "user"  # the final nudge, sent without tools


def test_api_agent_mode_falls_back_without_model(engine):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        res = client.post("/api/chat", json={"message": f"Does {ESBUILD} affect vite 5.4.9?",
                                             "mode": "agent"}).json()
        assert res["intent"] == "advisory" and res["agentFallback"] and "esbuild@0.21.5" in res["answer"]
        res = client.post("/api/chat", json={"message": "hi", "mode": "structured"}).json()
        assert res["mode"] == "structured" and res["agentFallback"] is None


def test_thinking_is_stripped(monkeypatch):
    llm = LLM(SETTINGS)
    monkeypatch.setattr(llm, "_ollama_tools", lambda *a: AssistantTurn("Okay, let me think.\n</think>\n\nYes."))
    assert llm.chat_tools("s", [], None).content == "Yes."
    monkeypatch.setattr(llm, "_ollama_tools", lambda *a: AssistantTurn("<think>hmm</think>No."))
    assert llm.chat_tools("s", [], None).content == "No."


def test_agent_is_reminded_to_look_up(engine):
    llm, seen = scripted(
        AssistantTurn("Yes, it is affected."),
        AssistantTurn("", [ToolCall("c1", "lookup_advisory", {"advisory_ids": [ESBUILD], "apps": ["vite@5.4.9"]})]),
        AssistantTurn(f"Yes. vite 5.4.9 installs esbuild@0.21.5, affected by {ESBUILD}."),
    )
    out = run_agent(engine, llm, SETTINGS, f"Does {ESBUILD} affect vite 5.4.9?")
    assert [c["tool"] for c in out["toolCalls"]] == ["lookup_advisory"]
    assert out["answer"].startswith("Yes. vite 5.4.9")


def test_scoped_package_is_not_a_tracked_tool(engine):
    out = ToolBox(engine).call("app_exposure", {"app": "@nuxt/vite-builder", "version": "3.13.2"})
    assert not out["ok"] and "package_info" in out["text"]


# ---- round 4: tool calls corrected from what the user asked
def test_package_question_is_not_a_tool_lookup(engine):
    box = ToolBox(engine, question="Which known vulnerabilities affect @nuxt/vite-builder@3.13.2?")
    assert box._correct("app_exposure", {"app": "nuxt", "version": "3.13.2"}) == \
        ("package_info", {"package": "@nuxt/vite-builder", "version": "3.13.2"})


def test_who_maintains_a_package_uses_package_info(engine):
    box = ToolBox(engine, question="Who maintains the npm package esbuild?")
    assert box._correct("maintainer_risk", {"maintainer": "esbuild"}) == ("package_info", {"package": "esbuild"})


def test_uncovered_app_version_is_reported_not_found(engine):
    box = ToolBox(engine, question="My project uses @angular/cli 99.0.0. Is it affected by anything?")
    out = box.call("app_exposure", {"app": "@angular/cli", "version": "18.2.9"})
    assert out["ok"] is False and "99.0.0 is not in the data" in out["text"]


@pytest.mark.parametrize("bad", ["latest", "5.4.9"])
def test_invented_package_version_is_dropped(engine, bad):
    box = ToolBox(engine, question="Which version of esbuild does vite 5.4.9 use?")
    q = box.parsed("dependency_paths", {"package": "esbuild", "version": bad, "apps": ["vite@5.4.9"]})
    assert q.packages == {"esbuild": None}
