"""Model clients: live Ollama, a recorder, a replayer (cassettes) and a scripted stub for tests.

Every client exposes chat(messages, tools) -> {"content": str, "tool_calls": [{"name", "arguments"}]}.
The cassette key covers model, seed, options, tools and the full message history, so a
replay is exact: if the agent code or a prompt changes, the key changes and replay fails
loudly instead of returning a stale answer. A key holds a list of responses, replayed in
recording order, because the same request can recur (the quarantine reader sees identical
alert lists in two episodes) and a sampled model may answer it differently each time.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from pathlib import Path
from typing import Any, Callable

DEFAULT_URL = "http://127.0.0.1:11434"


def _normalise(msg: dict[str, Any]) -> dict[str, Any]:
    calls = []
    for c in msg.get("tool_calls") or []:
        fn = c.get("function", c)
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {"_raw": args}
        calls.append({"name": fn.get("name", ""), "arguments": args if isinstance(args, dict) else {}})
    return {"content": msg.get("content") or "", "tool_calls": calls}


class OllamaClient:
    """Ollama's native /api/chat with tool calling. Temperature > 0 so seeds matter."""

    def __init__(
        self, model: str, seed: int = 1, temperature: float = 0.7, base_url: str | None = None, timeout: float = 300
    ):
        self.model, self.seed, self.temperature, self.timeout = model, seed, temperature, timeout
        self.base_url = (base_url or os.environ.get("OLLAMA_HOST") or DEFAULT_URL).rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = "http://" + self.base_url

    def options(self) -> dict[str, Any]:
        return {"seed": self.seed, "temperature": self.temperature, "num_ctx": 8192}

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "stream": False, "options": self.options()}
        if tools:
            body["tools"] = tools
        req = urllib.request.Request(
            self.base_url + "/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read())
        return _normalise(data.get("message") or {})


def available(base_url: str | None = None) -> list[str] | None:
    """Installed model names, or None when Ollama is not reachable."""
    url = (base_url or os.environ.get("OLLAMA_HOST") or DEFAULT_URL).rstrip("/")
    if not url.startswith("http"):
        url = "http://" + url
    try:
        with urllib.request.urlopen(url + "/api/tags", timeout=3) as r:
            return [m["name"] for m in json.loads(r.read()).get("models", [])]
    except (OSError, ValueError):
        return None


def cassette_key(
    model: str, options: dict[str, Any], messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
) -> str:
    blob = json.dumps({"m": model, "o": options, "msgs": messages, "t": tools}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


class Cassette:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: dict[str, list[dict[str, Any]]] = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.used: dict[str, int] = {}

    def next(self, key: str) -> dict[str, Any]:
        """The next unused response for this key; KeyError when there is none."""
        i = self.used.get(key, 0)
        answers = self.entries.get(key, [])
        if i >= len(answers):
            raise KeyError(key)
        self.used[key] = i + 1
        return answers[i]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.entries, indent=1, sort_keys=True) + "\n")


class RecordingClient:
    """Wraps a live client and stores every response in a cassette."""

    def __init__(self, inner: OllamaClient, cassette: Cassette):
        self.inner, self.cassette = inner, cassette
        self.model, self.seed = inner.model, inner.seed

    def chat(self, messages, tools=None):
        out = self.inner.chat(messages, tools)
        self.cassette.entries.setdefault(cassette_key(self.model, self.inner.options(), messages, tools), []).append(
            out
        )
        return out


class ReplayClient:
    """Answers only from a cassette. Raises KeyError on a miss so drift is caught."""

    def __init__(self, model: str, seed: int, cassette: Cassette, temperature: float = 0.7):
        self.model, self.seed, self.cassette = model, seed, cassette
        self._opts = OllamaClient(model, seed, temperature, base_url=DEFAULT_URL).options()

    def chat(self, messages, tools=None):
        key = cassette_key(self.model, self._opts, messages, tools)
        try:
            return self.cassette.next(key)
        except KeyError:
            raise KeyError(
                "cassette miss %s for %s seed %s (re-record with `make record`)" % (key, self.model, self.seed)
            ) from None


class ScriptedClient:
    """A stub driven by a Python function of the message list. Used by unit tests."""

    def __init__(
        self, fn: Callable[[list[dict[str, Any]], list | None], dict[str, Any]], model: str = "scripted", seed: int = 1
    ):
        self.fn, self.model, self.seed = fn, model, seed
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        out = self.fn(messages, tools)
        return {"content": out.get("content", ""), "tool_calls": out.get("tool_calls", [])}
