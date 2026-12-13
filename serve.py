"""Serve the web page and a live call API on localhost, so the browser call simulator can talk to the real agent.

    python serve.py                   # http://localhost:8000  (model from .env / environment, see .env.example)

Without this server (e.g. on GitHub Pages) the page runs in replay mode: it plays back recorded evaluation calls.
"""
import json
import os
import secrets
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

from voiceagent.agent import Agent  # noqa: E402
from voiceagent.flow import Call  # noqa: E402
from voiceagent.llm import from_env  # noqa: E402

MAX_SESSIONS, MAX_CHARS, MAX_BODY = 200, 500, 4096
SESSIONS: dict[str, dict] = {}


def load_env(path: Path = ROOT / ".env") -> None:
    """Minimal .env reader (KEY=VALUE lines); real environment variables win."""
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def start(agent: Agent) -> dict:
    if len(SESSIONS) >= MAX_SESSIONS:  # drop the oldest call; this is a local demo server, not a call centre
        SESSIONS.pop(next(iter(SESSIONS)))
    sid = secrets.token_urlsafe(12)
    opening = agent.opening()
    SESSIONS[sid] = {"call": Call(), "history": [{"speaker": "agent", "text": opening}]}
    return {"session": sid, "reply": opening, "state": "greet", "done": False}


def turn(agent: Agent, sid: str, said: str) -> dict:
    s = SESSIONS.get(sid)
    if s is None:
        raise KeyError("unknown or expired session")
    said = said.strip()[:MAX_CHARS]
    if not said:
        raise ValueError("empty message")
    call = s["call"]
    if call.done:
        raise ValueError("call already ended")
    s["history"].append({"speaker": "customer", "text": said})
    t = agent.respond(call, s["history"])
    s["history"].append({"speaker": "agent", "text": t.reply})
    return {"reply": t.reply, "intent": t.intent, "state": call.state, "slots": call.slots, "guard": t.guard,
            "done": call.done, "outcome": call.outcome, "ms": round(t.ms)}


class Handler(SimpleHTTPRequestHandler):
    agent: Agent | None = None
    model_name = ""

    def _json(self, code: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def do_GET(self) -> None:
        if self.path == "/api/health":
            return self._json(200, {"ok": True, "model": self.model_name, "provider": os.getenv("LLM_PROVIDER", "ollama")})
        super().do_GET()

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_BODY:
            return self._json(413, {"error": "request too large"})
        try:
            data = json.loads(self.rfile.read(size) or b"{}")
            if self.path == "/api/start":
                return self._json(200, start(self.agent))
            if self.path == "/api/turn":
                return self._json(200, turn(self.agent, str(data.get("session", "")), str(data.get("text", ""))))
            return self._json(404, {"error": "not found"})
        except (KeyError, ValueError) as e:
            return self._json(400, {"error": str(e).strip("'")})
        except Exception as e:  # model unreachable, bad key, timeout: tell the page, keep the server up
            return self._json(502, {"error": f"model call failed: {type(e).__name__}"})


def main() -> None:
    load_env()
    model = from_env(cache=ROOT / "out" / "live_cache.jsonl")
    Handler.agent, Handler.model_name = Agent(model, variant=os.getenv("AGENT_VARIANT", "few_shot")), model.model
    port = int(os.getenv("PORT", "8000"))
    print(f"Live call simulator: http://localhost:{port}  (model {model.model} via {model.provider})")
    ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(ROOT / "docs"))).serve_forever()


if __name__ == "__main__":
    main()
