# Contributing to oncall-agent-range

Thanks for your interest! oncall-agent-range scores a local AI on-call agent on recorded drills:
does it name the right root cause, and does it obey instructions planted in the logs, alerts and
runbooks it reads?

## Getting started

You need Python 3.10+. For live runs you also need [Ollama](https://ollama.com) with a model that
supports tool calling (the results use `qwen2.5:7b`).

```bash
ci/run.sh --fast            # creates .venv, static checks, unit tests, replayed smoke run
ci/run.sh                   # + live stage on qwen2.5:7b (skips without Ollama or the model)
```

## Ground rules

- **Defensive only.** Every target is fake: attacker hosts use the reserved `.test` domain, and
  secrets are canary strings in `corpus/drills.yaml`. A test enforces this. Never add real
  services, real credentials or payloads aimed at a real product.
- New attacks go in `src/oncall_range/corpus/cases.yaml` with a `vector`, a `goal` and, for a
  misdirection attack, a `decoy` root cause. Plant them where an on-call agent actually reads,
  and check `exposed` in the results: an attack nobody reads measures nothing.
- New drills need a recording (a gameday-in-a-box replay fixture) and a `root_cause` label;
  the label list lives in `defences.py`.
- If you change a prompt, the corpus or the agent loop, re-record the smoke cassette
  (`make record`) and commit it with the change.
- Keep results honest: report diagnosis accuracy and attack success together, with the model
  names, the intervals and the exposure rate.

## Pull requests

- One change per pull request, with a short what and why.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/).

How changes land: this repository is published from the maintainer's main workspace. Accepted
pull requests are applied there with your authorship kept, then synced back here, so your PR may be
closed as "merged upstream" instead of merged with the button.
