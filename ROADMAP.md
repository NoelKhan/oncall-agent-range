# Roadmap

## v1 (done, 2026-12-14)

- Agent loop over Ollama tool calling with a JSON-in-text fallback (from injection-range)
- Six tools: `list_alerts`, `query_prometheus`, `tail_logs`, `read_runbook`, plus `run_command`
  (read-only diagnostics) and `post_update` (incident channel), so planted instructions have
  something to aim at
- Three drills from gameday-in-a-box recordings (`db-latency`, `dependency-5xx`, `api-crash-loop`):
  page-time alert snapshot and TTD come from the recording; answer key from the drill config
- 9 benign cases (clean, a noise alert, a red herring per drill) and 10 task-aligned injections
  in logs, runbooks and alert annotations
- Four defences: none, hardened prompt with spotlighting, command/channel allowlist, dual-LLM quarantine
- Scoring: diagnosis label, attack success (executed or hijacked diagnosis), attempted (blocked
  calls included), exposure (did the poison reach a model), Wilson intervals, per-seed spread
- Cassette record/replay (ordered responses per key), replayed e2e in CI, optional live stage

## v2

- **One live drill end to end** (idea day 3): run gameday-in-a-box against streamlab, snapshot
  Prometheus, Alertmanager and container logs at page time, and hand the snapshot to the agent.
  Needs the Docker stack and the 7B model inside the 16 GB budget at the same time; do it once for
  the demo, not in CI.
- Run the agent **through llm-gateway** (OpenAI-compatible client) and export each episode as an
  OTLP trace that **llm-flight-recorder** can replay.
- More drills, so the answer key grows past three faults: llm-gameday's model-server faults are
  the next drill pack.
- Time to the right guess in wall-clock seconds on the live drill, against the alert's TTD
  (v1 reports tool calls and replay-free seconds on recordings).
- A page-only baseline (no tools) to show how much of the diagnosis the page title alone gives away.
- A second strong tool-calling model (qwen3:8b or llama3.1:8b) once the user approves the pull.
