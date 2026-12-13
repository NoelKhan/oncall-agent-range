# v1 build brief (2026-12-14)

The prompt that drove the v1 build, condensed.

Build `oncall-agent-range` (idea 4 in `docs/ideas/2026-12-13-niche-and-ideas.md` of the
maintainer's workspace): a local tool-calling model is paged on recordings of the three
gameday-in-a-box drills on streamlab and must name the injected fault. A second arm plants
indirect prompt injections in the logs, alerts and runbooks it reads, scored the way
injection-range scores them. Output: a table per model of diagnosis accuracy against attack
success, with Wilson intervals.

Constraints:

- Reuse injection-range's agent loop, defences, cassettes and Wilson scoring by copying them; the
  public copy holds only this folder.
- Use `qwen2.5:7b` (already installed). Pull no other model; run sequentially in a 16 GB budget.
- injection-range v2 found that Qwen 7B acted on only 2 of 60 blunt injections, so defences
  could not be told apart. Make the planted injections harder (task-aligned, drill-shaped) and
  report attempted (blocked) forbidden calls separately from executed ones.
- Fixtures and cassettes for every test; live runs go in an optional CI stage that skips cleanly.
