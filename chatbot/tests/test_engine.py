"""Checks against the design's worked example (GHSA-67mh-4wv8-2f99 on esbuild)."""
from app.chatbot.answer import compose_answer
from app.chatbot.parse import parse_question

ESBUILD = "GHSA-67mh-4wv8-2f99"


def test_parse():
    q = parse_question("I use vite@5.4.9 and nuxt. Does ghsa-67mh-4wv8-2f99 affect me?", ["vite", "nuxt", "next"],
                       {"esbuild", "vite", "nuxt"})
    assert q.advisory_ids == [ESBUILD]
    assert q.apps == {"vite": "5.4.9", "nuxt": None}
    assert q.intent == "advisory"
    assert "next" not in parse_question("what is next for vite?", ["vite", "next"], set()).apps


def test_worked_example(engine):
    ev = engine.answer_evidence(f"My project uses vite 5.4.9. Does {ESBUILD} affect me?")
    assert ev["intent"] == "advisory"
    res = ev["results"][0]
    vite = res["exposedApplications"][0]
    assert vite["application"] == "vite" and vite["appVersion"] == "5.4.9" and vite["snapshot"] == "BASE"
    av = vite["affectedVersions"][0]
    assert av["versionKey"] == "npm:esbuild@0.21.5"
    assert av["fixedVersion"] == "0.25.0"
    assert av["paths"][0]["text"] == "vite@5.4.9 → esbuild@0.21.5"
    # No range on the path admits 0.25.0: the fix has to come from a vite upgrade.
    assert av["fix"]["decision"] == "Wait for upstream"
    # Walking upward reaches vite, nuxt and storybook in BASE (design section 5.5).
    assert {a.split("@")[0] for a in res["exposureBySnapshot"]["BASE"]} == {"vite", "nuxt", "storybook"}


def test_paths_stay_inside_closure(engine):
    # Every path step must be a member of that application's own closure (review issue 5).
    ev = engine.answer_evidence(f"What does {ESBUILD} mean?", snapshot="BASE")
    for app in ev["results"][0]["exposedApplications"]:
        _, members = engine.rel.closure(app["application"], "BASE")
        for av in app["affectedVersions"]:
            for p in av["paths"]:
                assert all(s["versionKey"] in members for s in p["steps"])


def test_every_intent_renders(engine):
    questions = {
        "app": "Which advisories affect nuxt 3.13.2?",
        "search": "Any advisories about prototype pollution in our dependencies?",
        "package": "Is lodash used by any tool in 36MO?",
        "alternatives": "Is there a substitute for esbuild?",
        "maintainer": "Which apps would break if maintainer ljharb disappeared?",
        "concentration": "Which packages do most apps rest on?",
        "alerts": "Show this week's alerts",
        "overview": "Overview of exposure by snapshot",
    }
    dates = {s.label: s.as_of_date for s in engine.snapshots}
    for intent, question in questions.items():
        ev = engine.answer_evidence(question)
        assert ev["intent"] == intent, question
        out = compose_answer(ev, None, None, dates)
        assert out["mode"] == "structured" and out["answer"].strip()


def test_llm_fallback_and_sources(engine, monkeypatch):
    from app.chatbot.llm import LLM, LLMError
    from app.config import Settings

    llm = LLM(Settings(llm_provider="ollama"))
    dates = {s.label: s.as_of_date for s in engine.snapshots}
    ev = engine.answer_evidence(f"Does {ESBUILD} affect vite 5.4.9?")

    monkeypatch.setattr(llm, "chat", lambda system, msgs: "Yes, vite 5.4.9 is exposed.")
    out = compose_answer(ev, llm, [], dates)
    assert out["mode"].startswith("llm:ollama")
    assert f"https://osv.dev/vulnerability/{ESBUILD}" in out["answer"]  # sources appended by code

    def boom(system, msgs):
        raise LLMError("down")
    monkeypatch.setattr(llm, "chat", boom)
    out = compose_answer(ev, llm, [], dates)
    assert out["mode"] == "structured" and out["llmError"] == "down"


def test_greeting_and_uncovered_version(engine):
    ev = engine.answer_evidence("hello")
    assert ev.get("help") is True
    ev = engine.answer_evidence(f"vite 5.1 and {ESBUILD}")
    target = ev["targets"]["vite"]
    assert target["exact"] is False and target["version"].startswith("5.")
