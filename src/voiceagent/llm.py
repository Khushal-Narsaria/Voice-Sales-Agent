"""Small chat client with an on-disk cache: local open-source models via Ollama, or any hosted OpenAI-compatible API.

Every request and response is cached by a hash of (model, messages, options), so an evaluation can be re-run and
re-scored exactly, and the measured latency of the original call is kept with the cached answer.
"""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

import httpx

OLLAMA = "http://localhost:11434/api/chat"


class ChatModel:
    def __init__(self, model: str, cache: Path | None = None, url: str = OLLAMA, timeout: float = 180,
                 provider: str = "ollama", api_key: str | None = None):
        if provider not in ("ollama", "openai"):
            raise ValueError(f"unknown LLM provider: {provider!r} (use 'ollama' or 'openai')")
        if provider == "openai" and not api_key:
            raise ValueError("LLM_PROVIDER=openai needs LLM_API_KEY")
        self.model, self.url, self.timeout, self.provider, self.api_key = model, url, timeout, provider, api_key
        self.cache_path = cache
        self._cache: dict[str, dict] = {}
        self._lock = threading.Lock()
        if cache and cache.exists():
            for line in cache.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                self._cache[row["key"]] = row

    def chat(self, messages: list[dict], json_mode: bool = False, temperature: float = 0.3, seed: int = 0,
             max_tokens: int = 220) -> tuple[str, float]:
        """Return (text, latency in ms). Cached answers return the latency measured when they were generated."""
        options = {"temperature": temperature, "seed": seed, "num_predict": max_tokens, "num_ctx": 4096}
        key = hashlib.sha256(json.dumps([self.model, messages, options, json_mode], ensure_ascii=False).encode()).hexdigest()
        if key in self._cache:
            row = self._cache[key]
            return row["text"], row["ms"]
        if self.provider == "openai":
            return self._remember(key, *self._openai(messages, json_mode, temperature, seed, max_tokens))
        body = {"model": self.model, "messages": messages, "stream": False, "options": options, "keep_alive": "10m"}
        if json_mode:
            body["format"] = "json"
        for attempt in range(3):  # Ollama occasionally returns 500 under memory pressure; retry with a pause
            start = time.perf_counter()
            r = httpx.post(self.url, json=body, timeout=self.timeout)
            if r.status_code < 500:
                break
            if attempt == 1 and "format" in body:  # JSON-constrained decoding can fail on some Devanagari output;
                body = {k: v for k, v in body.items() if k != "format"}  # fall back to free text (the caller parses JSON)
            time.sleep(2)
        r.raise_for_status()
        ms = (time.perf_counter() - start) * 1000
        return self._remember(key, r.json()["message"]["content"], ms)

    def _openai(self, messages, json_mode, temperature, seed, max_tokens) -> tuple[str, float]:
        """One request to an OpenAI-compatible /chat/completions endpoint (OpenAI, Groq, Together, OpenRouter...)."""
        body = {"model": self.model, "messages": messages, "temperature": temperature, "seed": seed, "max_tokens": max_tokens}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        start = time.perf_counter()
        r = httpx.post(self.url.rstrip("/") + "/chat/completions", json=body, timeout=self.timeout,
                       headers={"Authorization": f"Bearer {self.api_key}"})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"], (time.perf_counter() - start) * 1000

    def _remember(self, key: str, text: str, ms: float) -> tuple[str, float]:
        row = {"key": key, "model": self.model, "text": text, "ms": round(ms, 1)}
        with self._lock:
            self._cache[key] = row
            if self.cache_path:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                with self.cache_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return text, ms


class ScriptedModel:
    """Stand-in model for tests and CI: returns queued answers in order."""

    def __init__(self, answers: list[str]):
        self.answers = list(answers)
        self.model = "scripted"
        self.calls: list[list[dict]] = []

    def chat(self, messages, json_mode=False, temperature=0.3, seed=0, max_tokens=220):
        self.calls.append(messages)
        return self.answers.pop(0), 1.0


def from_env(default_model: str = "qwen2.5:3b", cache: Path | None = None) -> ChatModel:
    """Build the model from environment variables (see .env.example). Defaults to local Ollama."""
    provider = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
    model = os.getenv("LLM_MODEL") or default_model
    if provider == "openai":
        url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
        return ChatModel(model, cache, url=url, provider="openai", api_key=os.getenv("LLM_API_KEY"))
    return ChatModel(model, cache, url=os.getenv("OLLAMA_URL", OLLAMA), provider=provider)
