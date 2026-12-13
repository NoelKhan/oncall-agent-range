export PYTHONPYCACHEPREFIX := $(CURDIR)/.data/pycache
export PIP_CACHE_DIR := $(CURDIR)/.data/pip-cache
SMOKE_MODEL := qwen2.5:7b
MODELS ?= $(SMOKE_MODEL)

.PHONY: ci ci-fast test run smoke record
ci:
	ci/run.sh
ci-fast:
	ci/run.sh --fast
test:
	.venv/bin/python -m pytest -q -p no:cacheprovider
# Full grid on models you already have (one at a time): make run MODELS=qwen2.5:7b
run:
	bin/oncall-agent-range run --models $(MODELS) --seeds 1,2,3
# Replay the recorded smoke cases (no Ollama needed).
smoke:
	bin/oncall-agent-range run --models $(SMOKE_MODEL) --seeds 1 --cases smoke --replay tests/cassettes/smoke.json --out .data/smoke-$$(date +%s)
# Re-record the smoke cassette after changing prompts, the corpus or the agent loop (needs Ollama).
record:
	bin/oncall-agent-range run --models $(SMOKE_MODEL) --seeds 1 --cases smoke --record .data/smoke-new.json --out .data/record-$$(date +%s)
	mv .data/smoke-new.json tests/cassettes/smoke.json
