"""Checks for the scorer itself: python -m pytest eval/test_scoring.py"""
from eval.run_eval import fact_score, score, verdict

SCREENSHOT = ("Yes, GHSA-67mh-4wv8-2f99 affects your project.\n- Tool: vite@5.4.9\n"
              "- Dependency Path: vite@5.4.9 → esbuild@0.21.5\n- Advisory: GHSA-67mh-4wv8-2f99 (MODERATE)\n"
              "- Fix: Requires esbuild@0.25.0\n\n---\n**Sources:** [GHSA-aaaa-bbbb-cccc](x)")


def test_verdicts():
    assert verdict(SCREENSHOT) == "yes"
    assert verdict("No. Your project is not affected: vite 5.4.9 does not install esbuild.") == "no"
    assert verdict("I couldn't find superfastjsonx in the tracked data.") == "no"
    assert verdict("I can only answer questions about npm supply-chain risk.") == "no"


def test_facts():
    assert fact_score(SCREENSHOT, {"type": "version_key", "value": "esbuild@0.21.5"}) == 1
    assert fact_score(SCREENSHOT, {"type": "any_of", "value": ["0.25.0"]}) == 1
    assert fact_score(SCREENSHOT, {"type": "any_of", "value": ["0.25"]}) == 0      # no partial versions
    assert fact_score(SCREENSHOT, {"type": "text", "value": "moderate"}) == 1
    assert fact_score("GHSA-a, GHSA-b", {"type": "id_set", "value": ["GHSA-a", "GHSA-b", "GHSA-c"], "need": 3}) == 2 / 3
    assert fact_score("17 advisories", {"type": "number", "value": 17}) == 1
    assert fact_score("170 advisories", {"type": "number", "value": 17}) == 0


def test_hallucination_and_sources_ignored():
    g = {"question": "My project uses vite 5.4.9. Does GHSA-67mh-4wv8-2f99 affect me?", "category": "affects_me",
         "expected_facts": [{"type": "version_key", "value": "esbuild@0.21.5"}],
         "expected_verdict": "yes", "expected_tools": ["lookup_advisory"], "expected_intents": ["advisory"]}
    res = {"answer": SCREENSHOT.replace("(MODERATE)", "(MODERATE), see also GHSA-2222-3333-4444"),
           "evidence": {"steps": []}, "toolCalls": [{"tool": "lookup_advisory"}], "elapsedMs": 41187}
    s = score(g, res)
    assert s["halluc_ids"] == ["GHSA-2222-3333-4444"] and not s["pass"] and s["tool_ok"]
    res["answer"] = SCREENSHOT
    assert score(g, res)["pass"]


def test_x_affects_y_verdicts():
    assert verdict("GHSA-rhx6-c78j-4q9w affects express@4.21.1 through path-to-regexp.") == "yes"
    assert verdict("No, GHSA-rhx6-c78j-4q9w does not affect express@4.21.1.") == "no"
