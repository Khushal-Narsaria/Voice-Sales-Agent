import json
import sys
from pathlib import Path

import pytest

from voiceagent import llm
from voiceagent.agent import Agent
from voiceagent.llm import ChatModel, ScriptedModel, from_env

sys.path.insert(0, str(Path(__file__).parents[1]))
import serve  # noqa: E402


class FakeResponse:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def test_from_env_defaults_to_local_ollama(monkeypatch):
    for k in ("LLM_PROVIDER", "LLM_MODEL", "OLLAMA_URL"):
        monkeypatch.delenv(k, raising=False)
    m = from_env()
    assert (m.provider, m.model, m.url) == ("ollama", "qwen2.5:3b", llm.OLLAMA)


def test_openai_provider_needs_a_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        from_env()


def test_unknown_provider_is_rejected():
    with pytest.raises(ValueError, match="unknown LLM provider"):
        ChatModel("x", provider="nope")


def test_openai_request_shape_and_cache(monkeypatch, tmp_path):
    sent = []

    def fake_post(url, json, timeout, headers):
        sent.append((url, json, headers))
        return FakeResponse({"choices": [{"message": {"content": '{"intent": "agree"}'}}]})

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    m = ChatModel("gpt-x", tmp_path / "c.jsonl", url="https://api.example.com/v1/", provider="openai", api_key="k")
    msgs = [{"role": "user", "content": "hi"}]
    assert m.chat(msgs, json_mode=True)[0] == '{"intent": "agree"}'
    url, body, headers = sent[0]
    assert url == "https://api.example.com/v1/chat/completions"
    assert body["response_format"] == {"type": "json_object"} and body["model"] == "gpt-x"
    assert headers["Authorization"] == "Bearer k"
    m.chat(msgs, json_mode=True)  # second identical call comes from the cache
    assert len(sent) == 1 and (tmp_path / "c.jsonl").exists()


def test_server_session_runs_a_call_to_its_end():
    serve.SESSIONS.clear()
    agent = Agent(ScriptedModel([json.dumps({"intent": "not_interested", "fields": {}, "evidence": {}, "reply": "Okay."})]))
    s = serve.start(agent)
    assert s["reply"] and not s["done"]
    out = serve.turn(agent, s["session"], "  not interested, please don't call  ")
    assert out["done"] and out["outcome"]
    with pytest.raises(ValueError):
        serve.turn(agent, s["session"], "hello again")


def test_server_rejects_bad_input():
    serve.SESSIONS.clear()
    agent = Agent(ScriptedModel([]))
    with pytest.raises(KeyError):
        serve.turn(agent, "missing", "hi")
    sid = serve.start(agent)["session"]
    with pytest.raises(ValueError):
        serve.turn(agent, sid, "   ")
