"""The rule-based answer opens with a yes/no verdict and ends with an Action list."""
from app.chatbot.answer import render_structured


def _ev(verdict, fixed="0.25.0", requirement="^0.21.3", targets=True):
    av = {"versionKey": "npm:esbuild@0.21.5", "relation": "DIRECT", "fixedVersion": fixed,
          "fixPublishedAt": None, "confirmCommand": "npm ls esbuild",
          "paths": [{"text": "vite@5.4.9 → esbuild@0.21.5"}],
          "fix": {"verdict": verdict, "decision": "x", "explanation": "y",
                  "blockingParent": "vite@5.4.9", "requirement": requirement}}
    r = {"advisory": {"osvId": "GHSA-67mh-4wv8-2f99", "severity": "MODERATE"},
         "exposedApplications": [{"application": "vite", "appVersion": "5.4.9", "snapshot": "BASE",
                                  "affectedVersions": [av],
                                  "minimumSafeUpgrade": {"application": "vite", "version": "6.2.2",
                                                         "snapshot": "18MO", "note": "n"}}],
         "notExposed": [], "fixes": [], "exposureBySnapshot": {}}
    return {"intent": "advisory", "snapshots": ["BASE"], "results": [r],
            "targets": {"vite": {"snapshot": "BASE", "version": "5.4.9", "exact": True}} if targets else {}}


def test_verdict_first_and_wait_action_gives_real_reason():
    text = render_structured(_ev("WAIT_FOR_APP"))
    assert text.startswith("**Yes, GHSA-67mh-4wv8-2f99 affects vite@5.4.9**")
    action = text.split("**✅ Action**")[1]
    assert "`npm ls esbuild`" in action
    assert 'only accepts `esbuild@"^0.21.3"`' in action      # semver range, not "breaks compatibility"
    assert "overrides" in action and "vite@6.2.2" in action


def test_refresh_lockfile_action():
    action = render_structured(_ev("REFRESH_LOCKFILE")).split("**✅ Action**")[1]
    assert "npm update esbuild" in action


def test_not_exposed_verdict():
    ev = _ev("WAIT_FOR_APP")
    ev["results"][0]["exposedApplications"] = []
    ev["results"][0]["notExposed"] = [{"application": "vite", "appVersion": "5.4.9", "snapshot": "BASE"}]
    text = render_structured(ev)
    assert text.startswith("**No, GHSA-67mh-4wv8-2f99 does not affect vite@5.4.9**")
    assert "Action" not in text


def test_wait_case_lists_two_options_with_risk():
    action = render_structured(_ev("WAIT_FOR_APP")).split("**✅ Action**")[1]
    assert "**Option 1:** Upgrade to **vite@6.2.2**" in action and "major version change (5.x → 6.x)" in action
    assert "**Option 2:** Force `esbuild@0.25.0`" in action and "⚠️ Risk" in action


def test_agent_flags_invented_commands():
    from app.chatbot.agent import _ungrounded
    steps = [{"arguments": {}, "text": "Confirm on your side: `npm ls esbuild`", "evidence": {}}]
    q = "Does it affect vite?"
    assert _ungrounded("Run `npm ls esbuild`.", steps, q, []) == []
    assert _ungrounded("Run `npm update esbuild`.", steps, q, []) == []
    bad = _ungrounded("Run `npm config set overrides esbuild`.", steps, q, [])
    assert bad == ["the command `npm config set overrides esbuild`"]
