"""Language model providers (step 4 of the chatbot).

All providers are called over plain HTTPS with httpx, so no vendor SDK is
required. LLM_PROVIDER selects one: ollama (default) | gemini | azure_openai | openai | anthropic | none.
Gemini uses its OpenAI-compatible endpoint: set LLM_PROVIDER=gemini and GEMINI_API_KEY.
If the call fails, the chatbot falls back to the structured answer.

MOVING TO AZURE (Ollama -> Azure OpenAI): no code change is needed in this file.
  1. Deploy a chat model (for example gpt-4o-mini) in an Azure OpenAI resource.
  2. Set LLM_PROVIDER=azure_openai, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT,
     AZURE_OPENAI_API_KEY (and AZURE_OPENAI_API_VERSION if your resource needs another one).
  3. To use a managed identity instead of a key, replace the "api-key" header in
     _azure_openai() with "Authorization: Bearer <token>", where the token comes from
     azure.identity.DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").
The places that call the model are agent.run_agent() (through LLM.chat_tools()),
answer.compose_answer() and the query translator in main.engine() (through LLM.chat()).

Tool calling (the agent) keeps one neutral transcript and converts it per provider:
  {"role": "user"|"system", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "arguments": dict}]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str}
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field

import httpx

from app.config import Settings

log = logging.getLogger(__name__)
THINK_RE = re.compile(r"<think>.*?(</think>|$)", re.S)


class LLMError(RuntimeError):
    pass


# Per-thread deadline (time.time() value) set by the agent: model calls are cut to the time left.
_call_limit = threading.local()


def set_deadline(deadline: float | None) -> None:
    _call_limit.deadline = deadline


def _time_left() -> float | None:
    deadline = getattr(_call_limit, "deadline", None)
    return None if deadline is None else deadline - time.time()


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    # Provider data that must be sent back with the call, e.g. Gemini 3's thought_signature
    # (OpenAI-compatible "extra_content"); without it the next request is refused with 400.
    extra: dict = field(default_factory=dict)


@dataclass
class AssistantTurn:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)

    def message(self) -> dict:
        return {"role": "assistant", "content": self.content,
                "tool_calls": [vars(c) for c in self.tool_calls]}


def _args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


class LLM:
    def __init__(self, s: Settings):
        self.s = s
        self.provider = s.llm_provider.lower()
        self._think_unsupported = False   # set once Ollama refuses the "think" flag for this model
        self._reasoning_unsupported: set[str] = set()  # Gemini models that refused reasoning_effort
        self._model_down_until: dict[str, float] = {}    # Gemini model -> time until it is skipped

    @property
    def enabled(self) -> bool:
        return self.provider not in ("", "none", "off")

    @property
    def label(self) -> str:
        model = {
            "ollama": self.s.ollama_model, "azure_openai": self.s.azure_openai_deployment,
            "openai": self.s.openai_model, "anthropic": self.s.anthropic_model, "gemini": self.s.gemini_model,
        }.get(self.provider, "")
        return f"{self.provider}:{model}" if model else self.provider

    def reachable(self) -> bool | None:
        """Quick check used by /api/health. None = not checked for this provider."""
        if self.provider != "ollama":
            return None
        try:
            tags = httpx.get(f"{self.s.ollama_base_url.rstrip('/')}/api/tags", timeout=3).json()
        except (httpx.HTTPError, ValueError):
            return False
        names = {m.get("name") for m in tags.get("models", [])}
        return self.s.ollama_model in names or f"{self.s.ollama_model}:latest" in names

    def warm_up(self) -> None:
        """Load the Ollama model into memory and keep it there (OLLAMA_KEEP_ALIVE), so the first
        question does not pay the model's load time. Best effort: a failure only logs."""
        if self.provider != "ollama":
            return
        try:
            httpx.post(f"{self.s.ollama_base_url.rstrip('/')}/api/generate",
                       json={"model": self.s.ollama_model, "keep_alive": self.s.ollama_keep_alive,
                             "options": {"num_ctx": self.s.ollama_num_ctx}},
                       timeout=self.s.llm_timeout)
            log.info("ollama model %s loaded (keep_alive %s)", self.s.ollama_model, self.s.ollama_keep_alive)
        except httpx.HTTPError as exc:
            log.warning("could not preload the ollama model: %s", exc)

    def chat(self, system: str, messages: list[dict]) -> str:
        """messages: [{"role": "user"|"assistant", "content": str}, ...]"""
        try:
            fn = getattr(self, f"_{self.provider}")
        except AttributeError as exc:
            raise LLMError(f"unknown LLM_PROVIDER {self.provider!r}") from exc
        try:
            return fn(system, messages).strip()
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.provider} request failed: {exc}") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(f"{self.provider} returned an unexpected response: {exc}") from exc

    def chat_tools(self, system: str, messages: list[dict], tools: list[dict] | None) -> AssistantTurn:
        """One agent step: the model either answers (content) or asks for tools (tool_calls).

        tools: [{"name", "description", "parameters": JSON Schema}], or None to force a final answer.
        messages use the neutral transcript described in the module docstring.
        """
        try:
            fn = getattr(self, f"_{self.provider}_tools")
        except AttributeError as exc:
            raise LLMError(f"LLM_PROVIDER {self.provider!r} does not support tool calling") from exc
        try:
            turn = fn(system, messages, tools or None)
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.provider} request failed: {exc}") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(f"{self.provider} returned an unexpected response: {exc}") from exc
        # Thinking models (qwen3, deepseek-r1) may leak their reasoning into the content,
        # sometimes without the opening <think> tag.
        content = turn.content or ""
        if "</think>" in content:
            content = content.rsplit("</think>", 1)[1]
        turn.content = THINK_RE.sub("", content).strip()
        return turn

    # ------------------------------------------------------------ providers
    def _post(self, url: str, json: dict, headers: dict | None = None, timeout: float | None = None) -> dict:
        """POST and return JSON. 429 and 5xx are retried LLM_MAX_RETRIES times (max 5 s wait each).
        Every call is logged with its status and time; a failure also logs the response body."""
        for attempt in range(max(0, self.s.llm_max_retries) + 1):
            left = _time_left()
            if left is not None and left <= 0:
                raise LLMError("agent deadline reached")
            limit = timeout or self.s.llm_timeout
            limit = min(limit, max(left, 0.5)) if left is not None else limit
            t = time.time()
            resp = httpx.post(url, json=json, headers=headers or {}, timeout=limit)
            log.info("llm %s model=%s -> HTTP %s in %.2fs", self.provider, json.get("model", "-"),
                     resp.status_code, time.time() - t)
            if resp.status_code >= 400:
                log.warning("llm %s error body: %s", self.provider, (resp.text or "")[:600])
            if resp.status_code not in (429, 500, 502, 503, 504) or attempt >= self.s.llm_max_retries:
                break
            try:
                wait = float(resp.headers.get("retry-after", ""))
            except ValueError:
                wait = 1.0 * 2 ** attempt
            wait = min(max(wait, 1.0), 5.0)
            log.warning("%s answered %s; retrying in %.0f s", self.provider, resp.status_code, wait)
            time.sleep(wait)
        resp.raise_for_status()
        return resp.json()

    def _ollama(self, system, messages):
        # Local default. Needs `ollama serve` and `ollama pull <OLLAMA_MODEL>` on the same
        # machine (or OLLAMA_BASE_URL pointing at it).
        # MOVING TO AZURE: Ollama is not available as a managed Azure service; switch to
        # _azure_openai() through LLM_PROVIDER=azure_openai instead of hosting Ollama.
        body = {"model": self.s.ollama_model, "stream": False, "keep_alive": self.s.ollama_keep_alive,
                "options": {"temperature": self.s.llm_temperature, "num_ctx": self.s.ollama_num_ctx},
                "messages": [{"role": "system", "content": self._ollama_system(system)}, *messages]}
        return self._ollama_chat(body)["message"]["content"]

    def _ollama_chat(self, body: dict) -> dict:
        """POST /api/chat with the "think" flag when it is set. Models without a thinking mode
        (e.g. qwen3:4b-instruct) answer 400 "does not support thinking" to any think value, so
        retry once without it and stop sending it for this model."""
        url = f"{self.s.ollama_base_url.rstrip('/')}/api/chat"
        if self.s.ollama_think is not None and not self._think_unsupported:
            try:
                return self._post(url, dict(body, think=self.s.ollama_think))
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 400:
                    raise
                log.info("ollama refused think=%s for %s (%s); retrying without it", self.s.ollama_think,
                         self.s.ollama_model, exc.response.text[:200])
                self._think_unsupported = True
        return self._post(url, body)

    def _ollama_system(self, system: str) -> str:
        """With thinking off, also add Qwen3's /no_think switch: the "think" flag alone is ignored by
        some qwen3 builds, which then reason for minutes before every answer. Other models ignore it."""
        if self.s.ollama_think is False and "qwen3" in self.s.ollama_model.lower():
            return system + "\n\n/no_think"
        return system

    def _openai_style(self, url, headers, model, system, messages, extra=None, timeout=None):
        body = {"messages": [{"role": "system", "content": system}, *messages],
                "temperature": self.s.llm_temperature, **(extra or {})}
        if model:
            body["model"] = model
        data = self._post(url, body, headers, timeout)
        return data["choices"][0]["message"]["content"]

    def _azure_openai(self, system, messages):
        # The Azure target for this project (design section 3, "Azure OpenAI (optional)").
        # Same request/response shape as OpenAI; the deployment name is in the URL.
        if not (self.s.azure_openai_endpoint and self.s.azure_openai_deployment and self.s.azure_openai_api_key):
            raise LLMError("Azure OpenAI needs AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT, AZURE_OPENAI_API_KEY")
        url = (f"{self.s.azure_openai_endpoint.rstrip('/')}/openai/deployments/{self.s.azure_openai_deployment}"
               f"/chat/completions?api-version={self.s.azure_openai_api_version}")
        return self._openai_style(url, {"api-key": self.s.azure_openai_api_key}, None, system, messages)

    def _openai(self, system, messages):
        if not self.s.openai_api_key:
            raise LLMError("OPENAI_API_KEY is not set")
        return self._openai_style(f"{self.s.openai_base_url.rstrip('/')}/chat/completions",
                                  {"Authorization": f"Bearer {self.s.openai_api_key}"}, self.s.openai_model,
                                  system, messages)

    # Google Gemini (OpenAI-compatible endpoint). Models are tried in order (GEMINI_MODEL, then
    # GEMINI_FALLBACK_MODELS): 404 / 429 / 5xx / timeout moves on to the next one at once and skips the
    # failed model for a minute. A model that refuses reasoning_effort (400) is retried without it.
    FAILOVER_STATUS = (404, 429, 500, 502, 503, 504)

    def _gemini_models(self) -> list[str]:
        models = [self.s.gemini_model] + [m.strip() for m in self.s.gemini_fallback_models.split(",") if m.strip()]
        models = list(dict.fromkeys(models))
        now = time.time()
        up = [m for m in models if self._model_down_until.get(m, 0) <= now]
        # models marked down still get a try, last, soonest-to-recover first (so a 503 on the primary never
        # leaves only a retired fallback in the list)
        down = sorted((m for m in models if m not in up), key=lambda m: self._model_down_until[m])
        return up + down

    def _gemini_call(self, send):
        if not self.s.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not set")
        url = f"{self.s.gemini_base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {self.s.gemini_api_key}"}
        models = self._gemini_models()
        failures = []
        for i, model in enumerate(models):
            extra = {}
            if self.s.gemini_reasoning_effort and model not in self._reasoning_unsupported:
                extra["reasoning_effort"] = self.s.gemini_reasoning_effort
            try:
                try:
                    return send(url, headers, model, extra)
                except httpx.HTTPStatusError as exc:
                    if not extra or exc.response.status_code != 400:
                        raise
                    log.info("gemini refused reasoning_effort for %s; retrying without it", model)
                    self._reasoning_unsupported.add(model)
                    return send(url, headers, model, {})
            except (httpx.HTTPStatusError, httpx.TimeoutException, httpx.TransportError) as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                if status is not None and status not in self.FAILOVER_STATUS:
                    raise
                # 404 = model retired or unknown for this key: skip it for the rest of the run
                self._model_down_until[model] = time.time() + (86400 if status == 404 else 60)
                failures.append(f"{model} {status or type(exc).__name__}")
                if i == len(models) - 1:
                    raise LLMError(f"gemini request failed: every model failed ({', '.join(failures)})") from exc
                log.warning("gemini model %s failed (%s); trying %s", model, status or type(exc).__name__,
                            models[i + 1])
        raise LLMError("no Gemini model available")

    def _gemini(self, system, messages):
        return self._gemini_call(lambda url, headers, model, extra: self._openai_style(
            url, headers, model, system, messages, extra, self.s.gemini_timeout))

    def _gemini_tools(self, system, messages, tools):
        return self._gemini_call(lambda url, headers, model, extra: self._openai_style_tools(
            url, headers, model, system, messages, tools, extra, self.s.gemini_timeout))

    def _anthropic(self, system, messages):
        if not self.s.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set")
        data = self._post("https://api.anthropic.com/v1/messages", {
            "model": self.s.anthropic_model, "max_tokens": 2000, "system": system,
            "temperature": self.s.llm_temperature, "messages": messages,
        }, {"x-api-key": self.s.anthropic_api_key, "anthropic-version": "2023-06-01"})
        return "".join(block.get("text", "") for block in data["content"] if block.get("type") == "text")

    # ------------------------------------------------------------ providers with tools (the agent)
    @staticmethod
    def _function_tools(tools):
        return [{"type": "function", "function": t} for t in tools]

    def _ollama_tools(self, system, messages, tools):
        # Needs a tool-capable model (`ollama show <model>` lists "tools"): qwen3, llama3.1, ...
        # A non-thinking model (e.g. qwen3:4b-instruct) is much faster here, since the agent
        # calls the model several times per question.
        # MOVING TO AZURE: not used on Azure; LLM_PROVIDER=azure_openai routes to _azure_openai_tools().
        msgs = [{"role": "system", "content": self._ollama_system(system)}]
        for m in messages:
            if m["role"] == "assistant":
                msgs.append({"role": "assistant", "content": m.get("content") or "",
                             "tool_calls": [{"function": {"name": c["name"], "arguments": c["arguments"]}}
                                            for c in m.get("tool_calls", [])]})
            elif m["role"] == "tool":
                msgs.append({"role": "tool", "content": m["content"], "tool_name": m["name"]})
            else:
                msgs.append({"role": m["role"], "content": m["content"]})
        body = {"model": self.s.ollama_model, "stream": False, "messages": msgs,
                "keep_alive": self.s.ollama_keep_alive, "options": {"temperature": self.s.llm_temperature, "num_ctx": self.s.ollama_num_ctx}}
        if tools:
            body["tools"] = self._function_tools(tools)
        msg = self._ollama_chat(body)["message"]
        calls = [ToolCall(c.get("id") or f"call_{i}", c["function"]["name"], _args(c["function"].get("arguments")))
                 for i, c in enumerate(msg.get("tool_calls") or [])]
        return AssistantTurn(msg.get("content") or "", calls)

    def _openai_style_tools(self, url, headers, model, system, messages, tools, extra=None, timeout=None):
        msgs = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "assistant":
                msg = {"role": "assistant", "content": m.get("content") or None}
                if m.get("tool_calls"):
                    msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                          "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])},
                                          **({"extra_content": c["extra"]} if c.get("extra") else {})}
                                         for c in m["tool_calls"]]
                msgs.append(msg)
            elif m["role"] == "tool":
                msgs.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
            else:
                msgs.append({"role": m["role"], "content": m["content"]})
        body = {"messages": msgs, "temperature": self.s.llm_temperature, **(extra or {})}
        if model:
            body["model"] = model
        if tools:
            body["tools"] = self._function_tools(tools)
        msg = self._post(url, body, headers, timeout)["choices"][0]["message"]
        calls = [ToolCall(c.get("id") or f"call_{i}", c["function"]["name"], _args(c["function"].get("arguments")),
                          c.get("extra_content") or {})
                 for i, c in enumerate(msg.get("tool_calls") or [])]
        return AssistantTurn(msg.get("content") or "", calls)

    def _azure_openai_tools(self, system, messages, tools):
        # MOVING TO AZURE: the agent's target. Use a deployment of a model that supports
        # function calling (gpt-4o-mini, gpt-4o, gpt-4.1-mini, ...) and an API version from
        # 2024-02-01 or later; the default AZURE_OPENAI_API_VERSION (2024-10-21) works.
        # Managed identity: same header swap as in _azure_openai().
        if not (self.s.azure_openai_endpoint and self.s.azure_openai_deployment and self.s.azure_openai_api_key):
            raise LLMError("Azure OpenAI needs AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT, AZURE_OPENAI_API_KEY")
        url = (f"{self.s.azure_openai_endpoint.rstrip('/')}/openai/deployments/{self.s.azure_openai_deployment}"
               f"/chat/completions?api-version={self.s.azure_openai_api_version}")
        return self._openai_style_tools(url, {"api-key": self.s.azure_openai_api_key}, None, system, messages, tools)

    def _openai_tools(self, system, messages, tools):
        if not self.s.openai_api_key:
            raise LLMError("OPENAI_API_KEY is not set")
        return self._openai_style_tools(f"{self.s.openai_base_url.rstrip('/')}/chat/completions",
                                        {"Authorization": f"Bearer {self.s.openai_api_key}"}, self.s.openai_model,
                                        system, messages, tools)

    def _anthropic_tools(self, system, messages, tools):
        if not self.s.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set")
        msgs: list[dict] = []
        for m in messages:
            if m["role"] == "assistant":
                blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]}
                           for c in m.get("tool_calls", [])]
                msgs.append({"role": "assistant", "content": blocks})
            elif m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                # Results of one step go back together in a single user turn.
                if msgs and msgs[-1]["role"] == "user" and isinstance(msgs[-1]["content"], list):
                    msgs[-1]["content"].append(block)
                else:
                    msgs.append({"role": "user", "content": [block]})
            else:
                msgs.append({"role": m["role"], "content": m["content"]})
        body = {"model": self.s.anthropic_model, "max_tokens": 2000, "system": system,
                "temperature": self.s.llm_temperature, "messages": msgs}
        if tools:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                             for t in tools]
        data = self._post("https://api.anthropic.com/v1/messages", body,
                          {"x-api-key": self.s.anthropic_api_key, "anthropic-version": "2023-06-01"})
        text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        calls = [ToolCall(b["id"], b["name"], b.get("input") or {}) for b in data["content"]
                 if b.get("type") == "tool_use"]
        return AssistantTurn(text, calls)
