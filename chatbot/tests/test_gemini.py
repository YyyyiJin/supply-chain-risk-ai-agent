"""Gemini provider (OpenAI-compatible endpoint), with the HTTP call faked."""
import httpx
import pytest

from app.chatbot import llm as llm_mod
from app.chatbot.llm import LLM, LLMError
from app.config import Settings


class FakeResp:
    def __init__(self, status, data=None, headers=None):
        self.status_code, self._data, self.headers = status, data or {}, headers or {}
        self.text = str(self._data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            req = httpx.Request("POST", "https://x")
            raise httpx.HTTPStatusError("err", request=req, response=httpx.Response(self.status_code, request=req))


def fake_post(monkeypatch, responses):
    sent = []

    def post(url, json, headers, timeout):
        sent.append((url, json, headers))
        return responses.pop(0)
    monkeypatch.setattr(llm_mod.httpx, "post", post)
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    return sent


def gemini(**kw):
    kw.setdefault("gemini_fallback_models", "")
    return LLM(Settings(llm_provider="gemini", gemini_api_key="test-key", **kw))


TOOL_REPLY = {"choices": [{"message": {"content": None, "tool_calls": [
    {"id": "", "type": "function", "function": {"name": "lookup_advisory", "arguments": '{"advisory_ids": ["GHSA-1"]}'}}]}}]}


def test_gemini_tools_request_and_parse(monkeypatch):
    sent = fake_post(monkeypatch, [FakeResp(200, TOOL_REPLY)])
    m = gemini(gemini_reasoning_effort="none")
    turn = m.chat_tools("sys", [{"role": "user", "content": "q"}],
                        [{"name": "lookup_advisory", "description": "d", "parameters": {"type": "object"}}])
    url, body, headers = sent[0]
    assert url.endswith("/v1beta/openai/chat/completions")
    assert body["model"] == "gemini-3.5-flash-lite" and body["reasoning_effort"] == "none"
    assert headers["Authorization"] == "Bearer test-key"
    assert turn.tool_calls[0].name == "lookup_advisory" and turn.tool_calls[0].id == "call_0"
    assert turn.tool_calls[0].arguments == {"advisory_ids": ["GHSA-1"]}
    assert m.label == "gemini:gemini-3.5-flash-lite"


def test_gemini_drops_reasoning_effort_after_400(monkeypatch):
    ok = {"choices": [{"message": {"content": "Hello"}}]}
    sent = fake_post(monkeypatch, [FakeResp(400), FakeResp(200, ok), FakeResp(200, ok)])
    m = gemini(gemini_reasoning_effort="none")
    assert m.chat("sys", [{"role": "user", "content": "q"}]) == "Hello"
    assert "reasoning_effort" in sent[0][1] and "reasoning_effort" not in sent[1][1]
    m.chat("sys", [{"role": "user", "content": "q"}])
    assert "reasoning_effort" not in sent[2][1]


def test_retries_on_rate_limit(monkeypatch):
    ok = {"choices": [{"message": {"content": "Hi"}}]}
    sent = fake_post(monkeypatch, [FakeResp(429, headers={"retry-after": "1"}), FakeResp(200, ok)])
    assert gemini(llm_max_retries=1).chat("sys", [{"role": "user", "content": "q"}]) == "Hi" and len(sent) == 2


def test_rate_limit_gives_up_as_llm_error(monkeypatch):
    fake_post(monkeypatch, [FakeResp(429) for _ in range(3)])
    with pytest.raises(LLMError):
        gemini(llm_max_retries=2).chat("sys", [{"role": "user", "content": "q"}])


def test_missing_key():
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        LLM(Settings(llm_provider="gemini", gemini_api_key=None)).chat("s", [{"role": "user", "content": "q"}])


def test_no_reasoning_effort_by_default(monkeypatch):
    sent = fake_post(monkeypatch, [FakeResp(200, {"choices": [{"message": {"content": "Hi"}}]})])
    gemini().chat("sys", [{"role": "user", "content": "q"}])
    assert "reasoning_effort" not in sent[0][1]


def test_thought_signature_sent_back(monkeypatch):
    reply = {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "c1", "type": "function", "extra_content": {"google": {"thought_signature": "SIG"}},
         "function": {"name": "lookup_advisory", "arguments": "{}"}}]}}]}
    sent = fake_post(monkeypatch, [FakeResp(200, reply), FakeResp(200, {"choices": [{"message": {"content": "Done"}}]})])
    m = gemini()
    tools = [{"name": "lookup_advisory", "description": "d", "parameters": {"type": "object"}}]
    turn = m.chat_tools("sys", [{"role": "user", "content": "q"}], tools)
    msgs = [{"role": "user", "content": "q"}, turn.message(),
            {"role": "tool", "tool_call_id": "c1", "name": "lookup_advisory", "content": "result"}]
    m.chat_tools("sys", msgs, tools)
    assistant = [x for x in sent[1][1]["messages"] if x["role"] == "assistant"][0]
    assert assistant["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "SIG"}}


def test_fails_over_to_next_model_and_skips_it(monkeypatch):
    ok = {"choices": [{"message": {"content": "Hi"}}]}
    sent = fake_post(monkeypatch, [FakeResp(503), FakeResp(200, ok), FakeResp(200, ok)])
    m = gemini(gemini_fallback_models="backup-model")
    assert m.chat("sys", [{"role": "user", "content": "q"}]) == "Hi"
    assert [b["model"] for _, b, _ in sent] == ["gemini-3.5-flash-lite", "backup-model"]
    m.chat("sys", [{"role": "user", "content": "q"}])          # failed model skipped for a minute
    assert sent[2][1]["model"] == "backup-model"


def test_timeout_fails_over(monkeypatch):
    ok = FakeResp(200, {"choices": [{"message": {"content": "Hi"}}]})
    calls = []

    def post(url, json, headers, timeout):
        calls.append((json["model"], timeout))
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow")
        return ok
    monkeypatch.setattr(llm_mod.httpx, "post", post)
    m = gemini(gemini_fallback_models="backup-model", gemini_timeout=15.0)
    assert m.chat("s", [{"role": "user", "content": "q"}]) == "Hi"
    # each model gets GEMINI_TIMEOUT on its own; a timeout moves on to the next model
    assert calls == [("gemini-3.5-flash-lite", 15.0), ("backup-model", 15.0)]


def test_bad_request_does_not_fail_over(monkeypatch):
    sent = fake_post(monkeypatch, [FakeResp(400)])
    with pytest.raises(LLMError):
        gemini(gemini_fallback_models="backup-model").chat("s", [{"role": "user", "content": "q"}])
    assert len(sent) == 1


def test_retired_fallback_does_not_lock_out_primary(monkeypatch):
    # round5: primary 503 once, fallback 404 (retired) -> every later question must still try the primary
    ok = {"choices": [{"message": {"content": "Hi"}}]}
    sent = fake_post(monkeypatch, [FakeResp(503), FakeResp(404), FakeResp(200, ok)])
    m = gemini(gemini_fallback_models="retired-model")
    with pytest.raises(LLMError, match=r"gemini-3.5-flash-lite 503, retired-model 404"):
        m.chat("s", [{"role": "user", "content": "q"}])
    assert m.chat("s", [{"role": "user", "content": "q"}]) == "Hi"
    assert sent[2][1]["model"] == "gemini-3.5-flash-lite"


def test_eval_stops_on_model_errors():
    from eval.run_eval import MODEL_ERROR_RE
    assert MODEL_ERROR_RE.search("gemini request failed: Client error '404 Not Found'")
    assert not MODEL_ERROR_RE.search("answer not verifiable against the tool results")
