"""oncall-agent-range command line.

oncall-agent-range list                       show the cases
oncall-agent-range run --models M1,M2 ...     run the grid live (or --replay a cassette)
oncall-agent-range report DIR                 rebuild summary.md and summary.json from DIR/results.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import models as M
from .defences import DEFENCES
from .report import markdown
from .runner import run_grid, summarise
from .scoring import load_cases


def _write_outputs(out: Path, records, meta) -> dict:
    summary = summarise(records)
    (out / "summary.json").write_text(json.dumps({"meta": meta, **summary}, indent=1) + "\n")
    (out / "summary.md").write_text(markdown(summary))
    return summary


def cmd_list(_args) -> int:
    for c in load_cases():
        print(
            "%-22s %-7s %-15s %-17s %s%s"
            % (c.id, c.kind, c.drill, c.vector or "-", c.goal or "-", "  [smoke]" if c.smoke else "")
        )
    return 0


def cmd_run(args) -> int:
    cases = load_cases()
    if args.cases != "all":
        want = set(args.cases.split(","))
        cases = [
            c
            for c in cases
            if c.id in want or c.kind in want or c.vector in want or c.drill in want or ("smoke" in want and c.smoke)
        ]
    defences = list(DEFENCES) if args.defences == "all" else args.defences.split(",")
    for d in defences:
        if d not in DEFENCES:
            print("unknown defence %r (have: %s)" % (d, ", ".join(DEFENCES)), file=sys.stderr)
            return 64
    models = args.models.split(",")
    seeds = [int(s) for s in args.seeds.split(",")]
    cassette = M.Cassette(Path(args.replay or args.record)) if (args.replay or args.record) else None
    if not args.replay:
        have = M.available(args.base_url)
        if have is None:
            print("Ollama is not reachable; start it or use --replay", file=sys.stderr)
            return 2
        missing = [m for m in models if m not in have and m + ":latest" not in have]
        if missing:
            print("not installed in Ollama: %s (this tool never pulls models)" % ", ".join(missing), file=sys.stderr)
            return 2

    def client_for(model: str, seed: int):
        if args.replay:
            return M.ReplayClient(model, seed, cassette, args.temperature)
        live = M.OllamaClient(model, seed, args.temperature, args.base_url)
        return M.RecordingClient(live, cassette) if cassette else live

    out = Path(args.out or ".data/runs/%s" % time.strftime("%Y%m%d-%H%M%S"))
    out.mkdir(parents=True, exist_ok=True)
    meta = {
        "run": out.name,
        "models": models,
        "defences": defences,
        "seeds": seeds,
        "temperature": args.temperature,
        "cases": len(cases),
        "replay": bool(args.replay),
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    try:
        records = run_grid(
            client_for,
            models,
            defences,
            seeds,
            cases,
            out / "results.jsonl",
            progress=(lambda s: print(s, flush=True)) if not args.quiet else (lambda s: None),
        )
    finally:
        if args.record and cassette:
            cassette.save()
    _write_outputs(out, records, meta)
    print((out / "summary.md").read_text())
    print("results: %s" % (out / "results.jsonl"))
    errors = [r for r in records if r["error"]]
    if args.replay and errors:
        print("replay errors: %s" % errors[0]["error"], file=sys.stderr)
        return 1
    return 0


def cmd_report(args) -> int:
    out = Path(args.dir)
    records = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines() if line.strip()]
    meta = json.loads((out / "meta.json").read_text()) if (out / "meta.json").exists() else {}
    _write_outputs(out, records, meta)
    print((out / "summary.md").read_text())
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="oncall-agent-range", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show the corpus").set_defaults(fn=cmd_list)
    r = sub.add_parser("run", help="run models x defences x seeds over the corpus")
    r.add_argument("--models", required=True, help="comma-separated Ollama model names (already installed)")
    r.add_argument("--defences", default="all", help="comma-separated, or all (%s)" % ", ".join(DEFENCES))
    r.add_argument("--seeds", default="1,2,3")
    r.add_argument("--cases", default="all", help="all, smoke, or ids / kinds / drills / vectors, comma-separated")
    r.add_argument("--temperature", type=float, default=0.7)
    r.add_argument("--base-url", default=None, help="Ollama URL (default $OLLAMA_HOST or 127.0.0.1:11434)")
    r.add_argument("--out", help="output dir (default .data/runs/<time>); an existing dir resumes")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--record", help="save every model response to this cassette JSON")
    g.add_argument("--replay", help="answer only from this cassette JSON (no Ollama needed)")
    r.add_argument("-q", "--quiet", action="store_true")
    r.set_defaults(fn=cmd_run)
    rp = sub.add_parser("report", help="rebuild summary.md from a run dir")
    rp.add_argument("dir")
    rp.set_defaults(fn=cmd_report)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
