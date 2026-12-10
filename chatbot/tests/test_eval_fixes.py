"""Regressions for the three defects found by the eval (see eval/README.md)."""
from app.chatbot.answer import render_structured
from app.chatbot.engine import off_topic


def test_fix_version_shown_when_no_tool_is_exposed(engine):
    # Exposed in older snapshots only: the answer used to omit "fixed in".
    ev = engine.answer_evidence("What is GHSA-rhx6-c78j-4q9w? Which version fixes it?")
    assert ev["results"][0]["fixes"][0]["fixedVersion"] == "0.1.12"
    assert "fixed in **0.1.12**" in render_structured(ev)


def test_concentration_phrasing(engine):
    ev = engine.answer_evidence("Which package versions do the most tracked tools depend on?")
    assert ev["intent"] == "concentration"


def test_unknown_package_is_not_found(engine):
    ev = engine.answer_evidence("Which vulnerabilities affect the npm package superfastjsonx@1.2.3?")
    assert ev["notFound"]["packages"] == ["superfastjsonx@1.2.3"]
    assert render_structured(ev).startswith("Not found")


def test_off_topic():
    assert off_topic("What's the weather in Boston today?")
    assert not off_topic("Any advisories about prototype pollution?")


def test_concentration_rephrased():
    from app.chatbot.parse import parse_question

    apps, pkgs = ["nuxt", "express"], {"nuxt", "express", "tar"}
    for q in ["What are the most common transitive dependencies across the tracked tools?",
              "top shared dependencies"]:
        assert parse_question(q, apps, pkgs).intent == "concentration", q
    # "most" next to severity words is not a concentration question
    assert parse_question("Which of nuxt's dependencies have the most severe advisories?", apps, pkgs).intent == "app"
