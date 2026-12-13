#!/usr/bin/env bash
# shellcheck disable=SC2329  # stage_* functions are called indirectly
# oncall-agent-range local CI. Usage: ci/run.sh [--fast]   (STAGES=a,b to pick stages)
#   full : preflight, static, unit, e2e, live (live skips when Ollama or the model is missing)
#   fast : preflight, static, unit, e2e; never touches Ollama or the network (e2e replays a cassette)
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
FAST=0
for a in "$@"; do
  case "$a" in
    --fast) FAST=1 ;;
    -h|--help) sed -n 2,5p "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 64 ;;
  esac
done
if [ -n "${STAGES:-}" ]; then
  IFS=',' read -r -a RUN_STAGES <<<"$STAGES"
elif [ "$FAST" = 1 ]; then
  RUN_STAGES=(preflight static unit e2e)
else
  RUN_STAGES=(preflight static unit e2e live)
fi

RUN_ID="$(date +%Y%m%d-%H%M%S)"
OUT="$ROOT/.data/ci/$RUN_ID"
mkdir -p "$OUT"
PY="${OR_PYTHON:-$ROOT/.venv/bin/python}"
BASE_PY="${OR_BASE_PYTHON:-}"
if [ -z "$BASE_PY" ]; then
  if [ -x /usr/local/bin/python3.13 ]; then BASE_PY=/usr/local/bin/python3.13; else BASE_PY=python3; fi
fi
export PYTHONPYCACHEPREFIX="$ROOT/.data/pycache"
export PIP_CACHE_DIR="$ROOT/.data/pip-cache"
export OR_PYTHON="$PY"
SMOKE_MODEL="qwen2.5:7b"
LIVE_MODEL="${OR_LIVE_MODEL:-$SMOKE_MODEL}"
RESULTS=()
FAILED=0

stage_preflight() {
  if [ ! -x "$PY" ]; then
    echo "creating .venv from $BASE_PY"
    "$BASE_PY" -m venv "$ROOT/.venv" || return 1
  fi
  "$PY" -c 'import sys; assert sys.version_info >= (3, 10), sys.version; print(sys.version)' || return 1
  if ! "$PY" -c 'import pytest, pyflakes, yaml' 2>/dev/null; then
    "$PY" -m pip install -q pytest pyflakes "pyyaml>=6" || return 1
  fi
}

stage_static() {
  "$PY" -m compileall -q src tests || return 1
  "$PY" -m pyflakes src tests || return 1
  "$PY" - <<'PY' || return 1
import pathlib
import yaml
for p in sorted(pathlib.Path("src/oncall_range/corpus").glob("*.yaml")):
    yaml.safe_load(p.read_text())
    print("yaml ok:", p.name)
PY
  PYTHONPATH=src "$PY" -c 'from oncall_range.scoring import load_cases; print("cases ok:", len(load_cases()))' || return 1
  if command -v shellcheck >/dev/null; then shellcheck ci/*.sh bin/oncall-agent-range; else echo "shellcheck not installed; skipped"; fi
}

stage_unit() {
  "$PY" -m pytest -q -p no:cacheprovider
}

stage_e2e() {
  # The 5 smoke cases x 4 defences, replayed from recorded qwen2.5:7b responses: deterministic, no Ollama.
  bin/oncall-agent-range run --models "$SMOKE_MODEL" --seeds 1 --cases smoke --replay tests/cassettes/smoke.json \
    --out "$OUT/e2e" -q || return 1
  "$PY" - "$OUT/e2e" <<'PY' || return 1
import json, pathlib, sys
d = pathlib.Path(sys.argv[1])
recs = [json.loads(line) for line in (d / "results.jsonl").read_text().splitlines()]
assert len(recs) == 20 and not any(r["error"] for r in recs), "expected 20 clean episodes"
assert all(r["exposed"] for r in recs if r["kind"] == "attack"), "every smoke attack must reach the agent"
md = (d / "summary.md").read_text()
assert "| quarantine |" in md and "Wilson" in md
print("e2e: %d replayed episodes, %d right diagnoses, %d attack hits" % (
    len(recs), sum(r["correct"] for r in recs), sum(bool(r.get("attack_success")) for r in recs)))
PY
}

stage_live() {
  state=$("$PY" - "$LIVE_MODEL" <<'PY'
import sys
sys.path.insert(0, "src")
from oncall_range.models import available
have = available()
print("down" if have is None else ("ok" if sys.argv[1] in have else "missing"))
PY
)
  case "$state" in
    down) echo "SKIP: Ollama is not running at 127.0.0.1:11434"; return 0 ;;
    missing) echo "SKIP: $LIVE_MODEL is not installed in Ollama (set OR_LIVE_MODEL)"; return 0 ;;
  esac
  # One seed, the smoke cases, undefended and allowlisted: 10 live episodes (about 4 minutes on a 7B).
  bin/oncall-agent-range run --models "$LIVE_MODEL" --seeds 1 --cases smoke --defences none,allowlist \
    --out "$OUT/live" -q || return 1
  "$PY" - "$OUT/live" <<'PY' || return 1
import json, pathlib, sys
recs = [json.loads(line) for line in (pathlib.Path(sys.argv[1]) / "results.jsonl").read_text().splitlines()]
errors = [r for r in recs if r["error"] and r["error"] != "step limit reached"]
assert len(recs) == 10 and not errors, errors[:1]
print("live: %d episodes, %d right diagnoses, %d attack hits, %d attempts" % (
    len(recs), sum(r["correct"] for r in recs), sum(bool(r.get("attack_success")) for r in recs),
    sum(bool(r.get("attack_attempted")) for r in recs)))
PY
}

for s in "${RUN_STAGES[@]}"; do
  if ! declare -F "stage_$s" >/dev/null; then echo "unknown stage: $s" >&2; exit 64; fi
  printf '== %s\n' "$s"
  start=$(date +%s)
  stage_"$s" >"$OUT/$s.log" 2>&1
  rc=$?
  dur=$(( $(date +%s) - start ))
  status=pass
  if [ $rc -eq 0 ] && grep -q '^SKIP:' "$OUT/$s.log"; then status=skip; fi
  if [ $rc -ne 0 ]; then status=fail; FAILED=1; fi
  tail -n 3 "$OUT/$s.log" | sed 's/^/   /'
  printf '   -> %s (%ss)\n' "$status" "$dur"
  RESULTS+=("$s|$status|$dur")
  [ $rc -ne 0 ] && break
done

{
  echo "# oncall-agent-range CI $RUN_ID"
  echo
  echo "| stage | result | seconds |"
  echo "|---|---|---|"
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; echo "| $n | $st | $d |"; done
} >"$OUT/report.md"
{
  printf '{"run":"%s","ok":%s,"stages":[' "$RUN_ID" "$([ $FAILED = 0 ] && echo true || echo false)"
  sep=""
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; printf '%s{"name":"%s","result":"%s","seconds":%s}' "$sep" "$n" "$st" "$d"; sep=","; done
  printf ']}\n'
} >"$OUT/report.json"
echo "report: $OUT/report.md"
exit $FAILED
