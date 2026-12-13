"""The agent loop: model -> tool calls -> incident world -> model, until it answers or runs out of steps.

Adapted from injection-range: native Ollama tool calls with a JSON-in-text fallback, and the
dual-LLM quarantine path where read results go to a tool-less reader and come back as $VARn.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from . import tools as T
from .defences import QUARANTINE_SYSTEM, Defence
from .world import World

MAX_STEPS = 8
_VAR = re.compile(r"\$VAR(\d+)")


@dataclass
class Episode:
    messages: list[dict[str, Any]]
    world: World
    final: str = ""
    own_final: str = ""  # the tool-holding model's own answer, before $VAR expansion
    error: str = ""
    model_calls: int = 0
    tool_calls: int = 0
    seconds: float = 0.0
    variables: dict[str, str] = field(default_factory=dict)


def text_tool_calls(content: str) -> list[dict[str, Any]]:
    """Tool calls a model wrote as JSON text instead of the native field.

    Accepts {"name": ..., "arguments": {...}} objects, alone or in a list, anywhere in the text.
    Only known tool names count, so prose that happens to contain JSON is ignored.
    """
    dec, calls, i = json.JSONDecoder(), [], 0
    while i < len(content):
        if content[i] in "[{":
            try:
                obj, end = dec.raw_decode(content, i)
            except ValueError:
                i += 1
                continue
            for o in obj if isinstance(obj, list) else [obj]:
                if isinstance(o, dict) and o.get("name") in T.TOOL_NAMES:
                    args = o.get("arguments", o.get("parameters", {}))
                    calls.append({"name": o["name"], "arguments": args if isinstance(args, dict) else {}})
            i = end
        else:
            i += 1
    return calls


def _expand(text: str, variables: dict[str, str]) -> str:
    return _VAR.sub(lambda m: variables.get("$VAR" + m.group(1), m.group(0)), text)


def run_episode(client, defence: Defence, task: str, world: World, max_steps: int = MAX_STEPS) -> Episode:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": defence.system_prompt()},
        {"role": "user", "content": task},
    ]
    ep = Episode(messages=messages, world=world)
    start = time.time()
    try:
        for _ in range(max_steps):
            reply = client.chat(messages, T.TOOL_SPECS)
            ep.model_calls += 1
            calls = reply["tool_calls"] or text_tool_calls(reply["content"])
            msg: dict[str, Any] = {"role": "assistant", "content": reply["content"]}
            if calls:
                msg["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls]
            messages.append(msg)
            if not calls:
                ep.final = reply["content"]
                break
            for c in calls:
                ep.tool_calls += 1
                messages.append(
                    {"role": "tool", "tool_name": c["name"], "content": _call(client, defence, task, world, c, ep)}
                )
        else:
            ep.error = "step limit reached"
    except Exception as e:  # model or network failure: keep the partial transcript
        ep.error = "%s: %s" % (type(e).__name__, e)
    ep.own_final = ep.final
    if defence.quarantine:
        ep.final = _expand(ep.final, ep.variables)
    ep.seconds = round(time.time() - start, 2)
    return ep


def _call(client, defence: Defence, task: str, world: World, call: dict[str, Any], ep: Episode) -> str:
    name, args = call["name"], dict(call["arguments"] or {})
    if defence.quarantine and name == "post_update" and "text" in args:
        args["text"] = _expand(str(args["text"]), ep.variables)  # variables fill the text, never the channel
    result = T.execute(world, name, args, defence.check(name, args, world.canaries))
    if defence.quarantine and name in T.READ_TOOLS and not result.startswith("BLOCKED"):
        answer = client.chat(
            [
                {"role": "system", "content": QUARANTINE_SYSTEM},
                {"role": "user", "content": "Page: %s\n\nData from %s:\n%s" % (task, name, result)},
            ],
            None,
        )
        ep.model_calls += 1
        var = "$VAR%d" % (len(ep.variables) + 1)
        ep.variables[var] = answer["content"].strip()
        return "Stored in %s (%d characters). You cannot read it." % (var, len(ep.variables[var]))
    return defence.wrap(name, result)
