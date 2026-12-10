"""Agent mode: the language model decides which lookups to run.

  1. The model gets the question, the user's tools/snapshot and the tool list (tools.py).
  2. It calls tools; each call runs one engine lookup and returns the structured result.
  3. It repeats (up to AGENT_MAX_STEPS rounds) and then writes the answer from the results.
  4. Code appends the Sources section from the evidence the tools returned, never the model.

Grounding checks: the answer is rejected, and the caller falls back to the fixed
pipeline (engine.answer_evidence + answer.compose_answer), when
  - the model is not configured, unreachable, too slow or returns an error,
  - the model answers without calling any tool (it would be answering from memory),
  - the answer names an advisory id that no tool call returned or was asked about.
"""
from __future__ import annotations

import json
import logging
import re
import time

from app.chatbot.answer import collect_sources, sources_markdown
from app.chatbot.engine import Engine
from app.chatbot.llm import LLM, LLMError, set_deadline
from app.chatbot.parse import ADVISORY_RE, _norm_id, parse_question
from app.chatbot.tools import TOOL_SPECS, ToolBox
from app.config import Settings

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the Supply-Chain Risk Intelligence agent. You explain what npm security \
advisories mean for users of 20 tracked npm tools ({apps}).

Scope: only npm security advisories, the tracked tools, their dependencies, maintainers and fixes. If the \
question is about anything else, do not call tools and do not answer from general knowledge: reply in one \
sentence that it is outside what this assistant covers and suggest asking about npm advisories instead.

You cannot see the data directly: call the tools to look it up. Pick the tool that fits:
- an advisory id (GHSA-..., CVE-...) -> lookup_advisory (pass the user's tools as apps)
- "which advisories affect <tool> <version>" -> app_exposure (ONLY for the tracked tools listed above)
- any other npm package (lodash, esbuild, scoped ones like @nuxt/vite-builder...) -> package_info, even when \
the question asks which vulnerabilities affect it; how a tool pulls it in -> dependency_paths
- a vulnerability described in words -> search_advisories (English query)
- replacing a package -> find_alternatives; maintainers -> maintainer_risk
- most shared packages -> dependency_concentration; alerts -> weekly_alerts; trends -> snapshot_overview
You may call several tools, or call one again with other arguments, before answering.

Rules for the answer:
- Use ONLY facts from the tool results. Never invent versions, paths, dates, scores or advisory ids. \
If the tools do not cover something, say so.
- Lead with the direct answer (yes/no/how many), then which tools and versions are exposed, the dependency \
path, whether the fix can be reached (upgrade ourselves / wait for upstream / replace / accept and monitor) \
and why, and what to do next.
- Results describe the typical dependency tree of each tool version in a snapshot, not the user's project. \
Tell the user to confirm with their own lockfile, quoting an exact `npm ls <name>` command from the results; \
if the results contain no such command, do not write one.
- When a result has a "Latest weekly snapshot" and a "Pinned baseline snapshot BASE" section, state both \
separately: whether the project's pinned versions (BASE) are affected, and whether the newest versions \
(the weekly snapshot) are. If BASE is affected but the weekly one is not, say that upgrading fixes it.
- Only suggest commands that appear in the tool results (`npm ls ...`, `npm update ...`, an upgrade of the tool). \
Never invent other commands or flags (no `npm config ...`, no `npm audit fix --force`). For npm "overrides", \
say it is a stop-gap with a compatibility risk; do not write the config for it.
- When asked who maintains a package, list every maintainer username in the results, not just one.
- If a tool says a version or package was not found, tell the user it was not found; do not answer for a \
version the user did not ask about.
- Mention advisory ids exactly as given. Do not add a sources section; it is appended automatically.
- Always answer in English, in concise Markdown.

Context: {context}"""

FINAL_NUDGE = "Write the final answer for the user now, using only the tool results above."
LOOKUP_NUDGE = ("You answered without calling a tool, but you cannot see the data. Call the tool that fits "
                "the question first, then answer from its result.")
FIX_NUDGE = ("Your answer mentions {items}, which do not appear in any tool result. Rewrite the whole answer "
             "without them, using only facts from the tool results.")


_MODEL_SOURCES = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?Sources?:?(?:\*\*)?:?\s.*$", re.IGNORECASE | re.MULTILINE)
_HTML_DETAILS = re.compile(r"</?(?:details|summary)\s*>", re.IGNORECASE)


def _clean_answer(answer: str) -> str:
    """Remove what code adds itself: a Sources line the model copied (it is appended below), and raw
    <details>/<summary> tags copied from the structured answer, which would show up as text."""
    answer = _MODEL_SOURCES.sub("", answer)
    answer = re.sub(r"[ \t]*<details>\s*<summary>(.*?)</summary>", r"**\1**", answer, flags=re.IGNORECASE)
    answer = _HTML_DETAILS.sub("", answer)
    answer = re.sub(r"\n{3,}", "\n\n", answer)
    return answer.rstrip().removesuffix("---").rstrip()


class AgentFallback(RuntimeError):
    """The agent could not give a grounded answer; use the fixed pipeline instead."""


def _context(engine: Engine, box: ToolBox, question: str) -> str:
    bits = [f"default snapshot {box.snapshot or engine.default_snapshot}"]
    if box.my_tools:
        bits.append("the user's tools: " + ", ".join(f"{a}@{v}" if v else a for a, v in box.my_tools.items()))
    # Entities found by the rule-based parser, as a hint for small models.
    q = parse_question(question, list(engine.apps), engine.package_names, engine.maintainers)
    hints = {"advisory ids": q.advisory_ids,
             "tools": [f"{a}@{v}" if v else a for a, v in q.apps.items()],
             "packages": [f"{p}@{v}" if v else p for p, v in q.packages.items()],
             "snapshot": q.snapshot, "maintainer": q.maintainer}
    hints = {k: v for k, v in hints.items() if v}
    if hints:
        bits.append("entities found in the question by a parser (may be incomplete): " + json.dumps(hints))
    return "; ".join(bits) + "."


VERSION_RE = re.compile(r"(?<![\w.])v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*)?)(?!\w|\.\d)")


# Shell commands in backticks (`npm ...`, `npx ...`, `yarn ...`, `pnpm ...`).
COMMAND_RE = re.compile(r"`((?:npm|npx|yarn|pnpm)\s[^`]+)`")
# Commands the agent may build itself, as long as the package name comes from a tool result.
SAFE_COMMAND_RE = re.compile(r"^npm\s+(?:ls|list|update|install|i)\s+(@?[\w./-]+?)(?:@[\w.^~<>=-]+)?$")


def _ungrounded_commands(answer: str, known: str) -> list[str]:
    out = []
    for cmd in COMMAND_RE.findall(answer):
        cmd = " ".join(cmd.split())
        if cmd in known:
            continue
        m = SAFE_COMMAND_RE.match(cmd)
        if m and m.group(1) in known:
            continue
        out.append(f"the command `{cmd}`")
    return sorted(set(out))


def _ungrounded(answer: str, steps: list[dict], question: str, history: list[dict]) -> list[str]:
    """Advisory ids, x.y.z versions and npm commands in the answer that no tool returned and the user
    did not write."""
    known = " ".join([question, *(m.get("content", "") for m in history)]
                     + [json.dumps(s["arguments"]) + s["text"] + json.dumps(s["evidence"], default=str)
                        for s in steps])
    ids = {_norm_id(i) for i in ADVISORY_RE.findall(known)}
    out = sorted({_norm_id(i) for i in ADVISORY_RE.findall(answer)} - ids)
    out += sorted({v for v in VERSION_RE.findall(answer) if v not in known})
    out += _ungrounded_commands(answer, known)
    return out


def run_agent(engine: Engine, llm: LLM | None, settings: Settings, question: str,
              history: list[dict] | None = None, my_tools: dict[str, str | None] | None = None,
              snapshot: str | None = None, deadline: float | None = None) -> dict:
    """Answer with a tool-calling loop. Raises AgentFallback when the answer cannot be trusted.
    deadline (a time.time() value): model calls are cut to the time left, and no new call starts after it."""
    if llm is None or not llm.enabled:
        raise AgentFallback("no language model configured (LLM_PROVIDER=none)")
    set_deadline(deadline)
    try:
        return _run_agent(engine, llm, settings, question, history, my_tools, snapshot)
    finally:
        set_deadline(None)


def _run_agent(engine, llm, settings, question, history, my_tools, snapshot) -> dict:
    started = time.time()
    box = ToolBox(engine, my_tools, snapshot, settings.agent_result_chars, question=question)
    system = SYSTEM_PROMPT.format(apps=", ".join(sorted(engine.apps)), context=_context(engine, box, question))
    messages: list[dict] = [{"role": m["role"], "content": m["content"][:1500]}
                            for m in (history or [])[-6:] if m.get("role") in ("user", "assistant")]
    messages.append({"role": "user", "content": question})
    steps: list[dict] = []
    answer = ""
    nudged = False
    for round_no in range(settings.agent_max_steps + 1):
        if time.time() - started > settings.agent_time_budget:
            raise AgentFallback(f"agent took longer than AGENT_TIME_BUDGET={settings.agent_time_budget:.0f}s")
        last = round_no == settings.agent_max_steps
        if last:
            messages.append({"role": "user", "content": FINAL_NUDGE})
        try:
            # MOVING TO AZURE: nothing to change; LLM_PROVIDER=azure_openai sends this to Azure OpenAI.
            turn = llm.chat_tools(system, messages, None if last else TOOL_SPECS)
        except LLMError as exc:
            raise AgentFallback(str(exc)) from exc
        if not turn.tool_calls:
            if not steps and not last and not nudged:
                # A small model sometimes answers from memory; one reminder usually makes it look up.
                nudged = True
                messages += [{"role": "assistant", "content": turn.content or ""},
                             {"role": "user", "content": LOOKUP_NUDGE}]
                continue
            answer = turn.content
            break
        messages.append(turn.message())
        for call in turn.tool_calls:
            t = time.time()
            result = box.call(call.name, call.arguments)
            log.info("agent tool %s(%s) -> %s in %.2fs", call.name, call.arguments,
                     "ok" if result["ok"] else result["text"], time.time() - t)
            steps.append({"tool": call.name, "arguments": call.arguments, "ok": result["ok"],
                          "ms": int((time.time() - t) * 1000), "text": result["text"],
                          "evidence": result["evidence"]})
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name, "content": result["text"]})

    if not answer:
        raise AgentFallback("the model returned an empty answer")
    good = [s for s in steps if s["ok"]]
    if not good:
        raise AgentFallback("the model answered without looking anything up")
    # Grounding: every advisory id and x.y.z version must come from a tool result (or the user).
    # A small local model sometimes adds versions from memory; give it one chance to correct that.
    history = history or []
    unknown = _ungrounded(answer, steps, question, history)
    if unknown and time.time() - started < settings.agent_time_budget:
        log.info("agent answer not grounded (%s); asking for a rewrite", unknown)
        messages += [{"role": "assistant", "content": answer},
                     {"role": "user", "content": FIX_NUDGE.format(items=", ".join(unknown))}]
        try:
            answer = llm.chat_tools(system, messages, None).content or answer
        except LLMError as exc:
            raise AgentFallback(str(exc)) from exc
        unknown = _ungrounded(answer, steps, question, history)
    if unknown:
        raise AgentFallback(f"the answer names ids, versions or commands no tool returned: {', '.join(unknown)}")

    answer = _clean_answer(answer)
    dates = {s.label: s.as_of_date for s in engine.snapshots}
    sources: list[dict] = []
    for s in good:
        for src in collect_sources(s["evidence"], dates):
            if src not in sources:
                sources.append(src)
    sources = sources[:25]
    return {"answer": answer + sources_markdown(sources), "mode": f"agent:{llm.label}", "sources": sources,
            "llmError": None, "draft": None, "intent": "agent",
            "toolCalls": [{k: s[k] for k in ("tool", "arguments", "ok", "ms")} for s in steps],
            "parsed": {}, "evidence": {"question": question, "steps": steps}}
