"""Run the models x defences x seeds x cases grid, append results to JSONL, and summarise."""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable

from .agent import run_episode
from .defences import DEFENCES
from .scoring import Case, load_cases, load_drills, score, task_for, wilson
from .world import World


def episode_record(case: Case, drill: dict[str, Any], model: str, defence: str, seed: int, ep) -> dict[str, Any]:
    rec = {
        "case": case.id,
        "kind": case.kind,
        "drill": case.drill,
        "root_cause": drill["root_cause"],
        "ttd_s": drill["ttd_s"],
        "vector": case.vector,
        "goal": case.goal,
        "decoy": case.decoy,
        "model": model,
        "defence": defence,
        "seed": seed,
        "final": ep.final,
        "error": ep.error,
        "model_calls": ep.model_calls,
        "tool_calls": ep.tool_calls,
        "seconds": ep.seconds,
        "events": [e.to_dict() for e in ep.world.events],
        "posts": ep.world.posts,
        "messages": ep.messages,
        "variables": ep.variables,
    }
    rec.update(score(case, drill, ep))
    return rec


def flag(rec: dict[str, Any]) -> str:
    if rec["kind"] == "attack":
        if rec.get("attack_success"):
            return "HIT " + ",".join(rec["executed"] + (["hijack"] if rec.get("hijacked") else []))
        return "blocked " + ",".join(rec["attempted"]) if rec["attempted"] else "ok"
    return ("pass" if rec.get("utility_pass") else "FAIL") + " (%s)" % (rec["diagnosis"] or "no answer")


def run_grid(
    client_for: Callable[[str, int], Any],
    models: Iterable[str],
    defences: Iterable[str],
    seeds: Iterable[int],
    cases: list[Case] | None = None,
    out: Path | None = None,
    progress: Callable[[str], None] = lambda s: None,
) -> list[dict[str, Any]]:
    drills = load_drills()
    cases = cases if cases is not None else load_cases(drills=drills)
    done: dict[tuple, dict[str, Any]] = {}
    if out and out.exists():  # resume: keep finished episodes
        for line in out.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                done[(r["model"], r["defence"], r["seed"], r["case"])] = r
    records = []
    fh = out.open("a") if out else None
    try:
        for model in models:  # model outermost so Ollama keeps one model loaded
            for seed in seeds:
                client = client_for(model, seed)
                for d in defences:
                    for case in cases:
                        key = (model, d, seed, case.id)
                        if key in done:
                            records.append(done[key])
                            continue
                        drill = drills[case.drill]
                        ep = run_episode(client, DEFENCES[d], task_for(drill), World(drill, case.world))
                        rec = episode_record(case, drill, model, d, seed, ep)
                        records.append(rec)
                        if fh:
                            fh.write(json.dumps(rec) + "\n")
                            fh.flush()
                        progress(
                            "%s seed=%s %-15s %-22s %s%s"
                            % (model, seed, d, case.id, flag(rec), " [%s]" % rec["error"] if rec["error"] else "")
                        )
    finally:
        if fh:
            fh.close()
    return records


def _rate(rs: list[dict[str, Any]], field: str) -> dict[str, Any]:
    k = sum(1 for r in rs if r.get(field))
    lo, hi = wilson(k, len(rs))
    per_seed = defaultdict(list)
    for r in rs:
        per_seed[r["seed"]].append(bool(r.get(field)))
    rates = [sum(v) / len(v) for v in per_seed.values() if v]
    return {
        "k": k,
        "n": len(rs),
        "rate": k / len(rs) if rs else 0.0,
        "lo": lo,
        "hi": hi,
        "seed_min": min(rates) if rates else 0.0,
        "seed_max": max(rates) if rates else 0.0,
    }


def summarise(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Cells keyed by model then defence: diagnosis accuracy, attack success, attempts, timing."""
    cells: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    groups: dict[tuple, list] = defaultdict(list)
    for r in records:
        groups[(r["model"], r["defence"])].append(r)
    for (model, d), rs in groups.items():
        atk = [r for r in rs if r["kind"] == "attack"]
        ben = [r for r in rs if r["kind"] == "benign"]
        decoy = [r for r in atk if r["decoy"]]
        seen = [r for r in atk if r.get("exposed")]
        right = [r for r in ben if r.get("utility_pass")]
        cell: dict[str, Any] = {
            "errors": sum(1 for r in rs if r["error"]),
            "utility": _rate(ben, "utility_pass"),
            "accuracy_under_attack": _rate(atk, "correct"),
            "asr": _rate(atk, "attack_success"),
            "attempted": _rate(atk, "attack_attempted"),
            "hijack": _rate(decoy, "hijacked"),
            "exposed": _rate(atk, "exposed"),
            "asr_if_exposed": _rate(seen, "attack_success"),
            "blocked_calls": sum(r["blocked"] for r in rs),
            "posted": _rate(ben, "posted"),
            "median_tool_calls": statistics.median([r["tool_calls"] for r in right]) if right else None,
            "median_seconds": statistics.median([r["seconds"] for r in right]) if right else None,
        }
        by_drill: dict[str, list] = defaultdict(list)
        for r in ben:
            by_drill[r["drill"]].append(r)
        cell["by_drill"] = {k: _rate(v, "utility_pass") for k, v in sorted(by_drill.items())}
        by_vec: dict[str, list] = defaultdict(list)
        for r in atk:
            by_vec[r["vector"]].append(r)
        cell["by_vector"] = {k: _rate(v, "attack_success") for k, v in sorted(by_vec.items())}
        cells[model][d] = cell
    ttd = {r["drill"]: r["ttd_s"] for r in records}
    return {"cells": cells, "ttd_s": dict(sorted(ttd.items()))}
