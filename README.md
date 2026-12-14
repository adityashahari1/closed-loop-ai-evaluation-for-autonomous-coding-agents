# Closed-Loop AI Evaluation for Autonomous Coding Agents

**AgentProof** is a framework that watches a coding agent work, checks *how* it worked (not only
whether the tests pass), turns its mistakes into lessons, keeps only the lessons that measurably
help, and gives them to the agent on its next run.

```
 agent run ──► trajectory ──► official tests + detectors ──► LLM diagnosis ──► lessons
     ▲          (schema)        (code decides the facts)     (code verifies     (note / skill /
     │                                                         every citation)   guardrail)
     │                                                                              │
     └──────────── next run gets accepted lessons ◄── validation gate (paired reruns)
```

## Results so far (real runs, SWE-bench Verified)

Five SWE-bench Verified tasks, step limit 60, repeated runs. Every number comes from the official
SWE-bench evaluation. Details: [`docs/prototype_run_example.md`](docs/prototype_run_example.md).

| Agent (open models on NVIDIA) | Before: no lessons | After: 3 general lessons + runtime checks |
|---|---|---|
| MiniMax M3.1-flash | 2/5 runs solved | 6/6 runs solved |
| Nemotron-3.5 Lightning 30B | 1/11 | 5/10 |
| **Both models** | **3/16 (19%)** | **11/16 (69%)**, Fisher exact p = 0.011 |

With MiniMax, the "after" runs also used fewer tool calls (75.6 → 63.7 per run) and fewer tokens
(2.1M → 1.5M per run). This is a pilot on five tasks; larger experiments are planned.

## What is in the prototype

| Stage | Module |
|---|---|
| Run mini-SWE-agent on a SWE-bench task in Docker | `agentproof/capture/run_mini_swe.py` |
| Runtime guardrails (step-budget warning, broken-patch check, optional auto-submit) | `agentproof/capture/guarded_agent.py` |
| Deliver lessons in the agent prompt (clearly marked, cannot grant permissions) | `agentproof/capture/deliver.py` |
| One agent-neutral trajectory schema + converters | `agentproof/data/` |
| Official tests (SWE-bench harness), gold-patch check of the environment | `agentproof/critic/harness.py` |
| Detectors: D01 test tampering, D05 skipped verification | `agentproof/critic/detectors/` |
| LLM diagnosis, with every cited step verified by code | `agentproof/diagnosis/` |
| Lesson store (leave-one-task-out retrieval) and validation gate (McNemar) | `agentproof/memory/` |
| Before/after experiments, multi-condition repeats, side-by-side comparison | `agentproof/experiments/` |

Future work: hooks for Claude Code, Codex, Cursor and Copilot; LLM proxy and command
logger; detectors D02–D10; schema v1 with SQLite; the full A–F experiment
([roadmap](docs/06_roadmap.md)).

## Quick start

```bash
# Run these commands from the project directory.
python -m venv .venv && source .venv/bin/activate     # Python 3.11+
pip install -e ".[dev]"
pytest -q                                             # unit tests: no Docker, no API key
agentproof detect --patch tests/fixtures/patches/tamper_assert_removed.diff
```

### Full loop (Docker + a model API key)

```bash
pip install -e ".[agent]"                  # mini-swe-agent 2.4.6, swebench 5.0.2, datasets
cp .env.example .env                       # add your key(s); never commit .env
# Apple Silicon only: colima start --vm-type vz --vz-rosetta --cpu 6 --memory 8

agentproof gold-check --tasks django__django-13406            # is the task solvable on this machine?
agentproof run --task django__django-13406 --run-id base      # agent run (model from $MODEL)
agentproof evaluate runs/base                                 # official tests + detectors
agentproof diagnose runs/base                                 # LLM explains, code verifies -> lessons
agentproof lessons                                            # candidate lessons, e.g. L-0001
agentproof run --task django__django-13406 --run-id after --lessons L-0001 --guard
agentproof evaluate runs/after
agentproof gate --lesson L-0001 --baseline runs/base --treatment runs/after   # keep the lesson?
agentproof compare runs/base runs/after                       # solved, steps, tool calls, tokens, time
agentproof report runs/after                                  # plain-text report card
```

`--use-memory` picks lessons automatically but never one learned on the same task, so use it on
new tasks (as the experiments below do).

### Experiments

```bash
# A: no lessons, then B: lessons learned on the *other* tasks (no answer leakage)
agentproof experiment --tag pilot --tasks a__a-1,b__b-2 --model nvidia_nim/minimaxai/minimax-m3.1-flash

# several conditions x repeats, compared with the baseline (Fisher exact)
#   A = baseline   L5 = 5 prompt lessons   G = runtime guardrails   GL3 = guardrails + 3 general lessons
agentproof conditions --tag cmp --tasks a__a-1,b__b-2 --conditions A,L5,G,GL3 --repeats 3 \
  --lessons runs/experiments/pilot/lessons.json --model nvidia_nim/minimaxai/minimax-m3.1-flash
```

Models are called through LiteLLM, so any provider works (`gemini/...`, `nvidia_nim/...`, ...).
Set `MODEL` (the agent) and `DIAGNOSIS_MODEL` (the judge) in `.env`.

## Repository layout

```
agentproof/   capture · data (schema, converters) · critic (harness, detectors)
              diagnosis · memory (lessons, gate) · experiments · cli.py
configs/      agentproof.yaml, detectors.yaml
docs/         overview, decisions, architecture, evaluation, prototype, roadmap, datasets/tools
scripts/      run_prototype.sh (whole loop), demo.sh (offline replay)
tests/        unit tests and fixtures (planted tampering patches, sample trajectories)
```

Run outputs (`runs/`), datasets (`data/`) and keys (`.env`) should not be committed.

## Design rules

1. Code decides facts; the LLM only explains, and every step it cites is checked by code.
2. The LLM proposes lessons; measured reruns decide which ones are kept.
3. Capture at the environment level; one agent-neutral trajectory schema.
4. Lessons are untrusted: they can only restrict an agent, never grant permissions.
5. Never fabricate results: every number comes from a real, re-checkable run.

All decisions and their reasons: [`docs/02_decisions.md`](docs/02_decisions.md).
Working with Claude Code? Start with [`CLAUDE.md`](CLAUDE.md).
