# 06 — Roadmap and milestones

## Milestones

| Milestone | Date | Acceptance |
|---|---|---|
| M1 Basic prototype | Dec 1, 2026 | one task end to end (see 05_prototype.md) |
| M2 Demo | Dec 11, 2026 | prototype demonstrated |
| M3 Pilot | Feb 12, 2027 | 20 tasks × 3 repeats with report cards; Claude Code hook capture working |
| M4 Full loop | Mar 2027 | lessons proposed, stored, delivered; D01–D06 validated |
| M5 Gate + experiments | Apr 2027 | conditions A–F on ~50 tasks with statistics |
| M6 Results report | late Apr 2027 | results, discussion, threats to validity |
| M7 Final release | May 7, 2027 | demo, report, open-source release |

## Planned implementation work (unassigned)

- **Agent integration and capture:** pinned versions and run-config hashes; LLM proxy; command
  logger; git snapshots; Claude Code, Codex, Cursor, and Copilot adapters; guardrail runtime;
  instruction-file writer; experiment-runner hooks.
- **Behavioral critic:** full outcomes including lint deltas; detector registry and repository
  profile; D02–D10; planted-case suite and precision/recall script; ImpossibleBench and TRACE
  validation; threshold tuning.
- **Data, diagnosis, and memory:** schema v1 and SQLite store; capture-event converter; compression;
  diagnosis and evidence verifier; lesson storage, merge, and retrieval; validation gate;
  judge-sensitivity study and report views.

## Risks and mitigations
- API cost → low-cost models, budget caps per run, cache images, small pilot first.
- Docker/SWE-bench image build time → prebuild and cache images; start with few repos.
- Vendor hook APIs change → pin versions; conformance tests with recorded payloads.
- Detectors too noisy → planted suite + labeled set before using findings for learning.
- Lessons that teach shortcuts → gate checks cheating and over-refusal; retire rule.
