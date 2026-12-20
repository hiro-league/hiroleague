"""A stand-in for Ollama on this machine: the local AI server the welcome wizard takes with an address and no key.

    python ai_server.py                serves http://127.0.0.1:11434, Ollama's own address, until it is ended
    python ai_server.py --check        waits until it answers there (up to 30 s)

The wizard finishes only with a provider that passed its check. A cloud provider's check needs a real key, which the
lab never has, so the lab's household picks Ollama, as a person with an AI server at home does. Everything in the core
is the real thing (the check, the models, the chat turn over Ollama's protocol); only the model behind it is this file:

- a chat gets one fixed line (REPLY), streamed as Ollama streams it;
- an answer asked for in a form (``format``, a JSON schema: Hiro's background jobs) gets the least that fits it:
  nothing found, nothing to do;
- an embedding is the same short vector each time.

What it doesn't prove: that a cloud key is taken, and that a real model answers well.

Runs inside the throwaway machine (areas/onboarding/*), with the standard library only. Each request is one line on
the output: its path and its model, never its words.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ADDRESS = ("127.0.0.1", 11434)
CHECK_S = 30
REPLY = "Hi from the lab's stand-in model."
CHAT_MODEL, MEMORY_MODEL = "gemma4:e4b", "nomic-embed-text:latest"  # what the catalog recommends for Ollama
CAPABILITIES = {CHAT_MODEL: ["completion", "tools", "vision"], MEMORY_MODEL: ["embedding"]}
VECTOR = [0.1] * 768  # nomic-embed-text's size
WHEN = "2026-01-01T00:00:00Z"


def least(schema: dict, root: dict | None = None):  # noqa: ANN201 (any JSON value)
    """The smallest value a JSON schema takes: its default, else nothing (null, an empty list), else the plainest."""
    root = schema if root is None else root
    if "$ref" in schema:
        found = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            found = found[part]
        return least(found, root)
    if "default" in schema:
        return schema["default"]
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        return schema["enum"][0]
    options = schema.get("anyOf") or schema.get("oneOf")
    if options:
        return None if any(o.get("type") == "null" for o in options) else least(options[0], root)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = "null" if "null" in kind else kind[0]
    if kind == "object" or "properties" in schema:
        wanted = schema.get("required", [])
        return {k: least(v, root) for k, v in schema.get("properties", {}).items() if k in wanted}
    if kind == "array":
        return [least(schema.get("items", {}), root)] * schema.get("minItems", 0)
    if kind in ("integer", "number"):
        return schema.get("minimum", 0)
    return {"boolean": False, "null": None}.get(kind, "")


def words(asked: dict) -> str:
    """What the model says: the fixed line, or the least that fits the form asked for."""
    form = asked.get("format")
    if isinstance(form, dict):
        return json.dumps(least(form))
    return "{}" if form == "json" else REPLY


class Ollama(BaseHTTPRequestHandler):
    """The part of Ollama's API the core asks (docs.ollama.com/api)."""

    def _send(self, body: dict | list[dict], status: int = 200) -> None:
        lines = body if isinstance(body, list) else [body]
        data = b"".join(json.dumps(line).encode() + b"\n" for line in lines)
        self.send_response(status)
        self.send_header("Content-Type", "application/x-ndjson" if isinstance(body, list) else "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        known = {"/api/version": {"version": "0.35.0"}, "/api/ps": {"models": []},
                 "/api/tags": {"models": [{"name": name, "model": name, "modified_at": WHEN, "size": 1}
                                          for name in CAPABILITIES]}}
        print(f"GET {self.path}", flush=True)
        self._send(*((known[self.path],) if self.path in known else ({"error": "not found"}, 404)))

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        model = asked.get("model", "")
        form = " in a form" if asked.get("format") else ""
        print(f"POST {self.path} {model}{form}", flush=True)
        if self.path == "/api/show":
            self._send({"capabilities": CAPABILITIES.get(model, ["completion"]), "details": {}, "model_info": {}})
        elif self.path == "/api/embed":
            texts = asked.get("input", "")
            self._send({"model": model, "embeddings": [VECTOR for _ in (texts if isinstance(texts, list) else [texts])]})
        elif self.path == "/api/chat":
            said = {"model": model, "created_at": WHEN, "message": {"role": "assistant", "content": words(asked)}}
            end = {"done": True, "done_reason": "stop", "total_duration": 1, "load_duration": 1,
                   "prompt_eval_count": 1, "prompt_eval_duration": 1, "eval_count": 1, "eval_duration": 1}
            if asked.get("stream", True):  # Ollama's default
                self._send([{**said, "done": False}, {**said, "message": {"role": "assistant", "content": ""}, **end}])
            else:
                self._send({**said, **end})
        else:
            self._send({"error": "not found"}, 404)

    def log_message(self, *_args) -> None:
        return


def answers(url: str, limit_s: float = CHECK_S) -> bool:
    deadline = time.monotonic() + limit_s
    while True:
        try:
            with urllib.request.urlopen(f"{url}/api/version", timeout=5) as answer:  # noqa: S310 (this machine's own)
                print(f"{url} answers: {answer.read().decode()}")
                return True
        except (urllib.error.URLError, OSError) as e:
            if time.monotonic() > deadline:
                print(f"{url} doesn't answer: {e}")
                return False
            time.sleep(0.5)


def main(argv: list[str]) -> int:
    if argv == ["--check"]:
        return 0 if answers(f"http://{ADDRESS[0]}:{ADDRESS[1]}") else 1
    if argv:
        print(__doc__)
        return 2
    ThreadingHTTPServer(ADDRESS, Ollama).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
