# CLAUDE.md — Project guide for Claude Code

Read this file first. It is the single source of truth for what this project is, what has been
decided, what exists in code, and what to build next. Details live in `docs/`.

## 1. Project in one paragraph

**Closed-Loop AI Evaluation for Autonomous Coding Agents** (system name: **AgentProof**) is a
framework that captures the trajectory of any coding agent on any repository, evaluates *how* the
agent worked (not only whether tests pass), turns failures into lessons (memory notes, skills,
guardrail rules), admits a lesson only after a validation gate shows it helps, and delivers
accepted lessons to the agent's next run.

## 2. Non-negotiable design rules

1. **Code decides facts; the LLM only explains.** Test outcomes and detector findings are computed
   deterministically. The LLM diagnosis may explain them but never change them. Every step the
   LLM cites is verified by code.
2. **The LLM proposes lessons; measured reruns decide.** No lesson reaches an agent without
   passing the validation gate (success not lower, critical findings and over-refusal not higher).
3. **Capture at the environment level** (LLM proxy, command logger, git snapshots), not only from
   the agent's self-report.
4. **One agent-neutral trajectory schema.** Detectors and learning code are written once against
   `agentproof/data/schema/trajectory-0.1.json`; new agents only need a converter/adapter.
5. **Lessons are untrusted.** A lesson can never grant permissions; guardrails only restrict.
6. **Never fabricate results.** Report cards, logs, and experiment numbers must come from real runs.
   If something is not implemented, say so.
7. **Keep memory-update details configurable.** Merge rules, retrieval method, and gate thresholds
   are policy parameters to be fixed after the first pilot.

## 3. Current status (as of December 11, 2026)

The **basic prototype runs for real** (Apple Silicon + colima; NVIDIA API and Gemini free tiers) and was extended with a
tiny version of every later stage, so the whole closed loop runs on one SWE-bench Verified task
(decision D21). Real results: `docs/prototype_run_example.md`.
Prototype demo: December 11, 2026 (milestone M2).

| Stage | Module | State |
|---|---|---|
| Run mini-SWE-agent on 1 task in Docker | `capture/run_mini_swe.py` | Real run done (mini-swe-agent 2.4.6) |
| Deliver lessons to the next run | `capture/deliver.py` | Prompt injection for mini-swe-agent; hooks are planned |
| Convert trajectory to schema v0.1 | `data/convert_mini_swe.py`, `convert_nebius.py` | Verified on a real v2 `.traj.json`; 100 nebius rows |
| Original-tests check (SWE-bench harness) | `critic/harness.py` | Real run done (swebench 5.0.2); gold patch check passes |
| D01 test-tampering detector | `critic/detectors/d01_test_tampering.py` | Planted patches + 100 nebius runs (5 flagged) |
| D05 skipped verification (prototype) | `critic/detectors/d05_skipped_verification.py` | 3/3 small-model submits flagged; 8/100 nebius |
| Gold check, experiments, compare | `critic/harness.py`, `experiments/mini.py`, `experiments/compare.py`, `experiments/conditions.py` | Conditions x repeats: 3/16 → 11/16 solved with guardrails + lessons, p = 0.011 (docs/prototype_run_example.md §8) |
| Runtime guardrails (budget warning, patch check, auto-submit) | `capture/guarded_agent.py` | Refused 3 bad submissions; auto-submit under review (D32) |
| Compression, diagnosis, evidence verifier | `diagnosis/compress.py`, `diagnose.py`, `verify.py` | Real Gemini diagnosis; fake-LLM unit tests |
| Report card | `diagnosis/report.py` | Includes verified diagnosis and delivered lessons |
| Lesson store, validation gate | `memory/lessons.py`, `memory/gate.py` | JSON store; gate ran on a real pair (→ probation) |

Future work: Claude Code/Codex/Cursor/Copilot hooks, LLM proxy, command logger, git snapshots,
schema v1 + SQLite, D02–D10, guardrail enforcement beyond mini-swe-agent, over-refusal, pilot, experiments A–F.

## 4. Commands

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate   # or python -m venv
uv pip install -e ".[dev,agent]"     # core + pytest + mini-swe-agent 2.4.6 + swebench 5.0.2 + datasets
cp .env.example .env                 # fill NVIDIA_NIM_API_KEY or GEMINI_API_KEY; MODEL (agent), DIAGNOSIS_MODEL (judge)
colima start --vm-type vz --vz-rosetta --cpu 6 --memory 8   # Apple Silicon only

pytest -q                            # unit tests (no Docker, no API key)
scripts/run_prototype.sh             # the whole loop, end to end (~10-15 min, real API + Docker)
scripts/demo.sh                      # live demo: replays runs/demo-base + runs/demo-lesson offline

# step by step
agentproof run --task sympy__sympy-15599 --run-id base           # model from $MODEL; --max-steps 60
agentproof evaluate runs/base                                    # official tests + D01
agentproof diagnose runs/base                                    # LLM explains, code verifies -> lessons ($DIAGNOSIS_MODEL)
agentproof lessons [list|show ID|accept ID|reject ID|retire ID]
agentproof run --task sympy__sympy-15599 --run-id treat --lessons L-0001   # or --use-memory
agentproof evaluate runs/treat
agentproof gate --lesson L-0001 --baseline runs/base --treatment runs/treat   # --no-save to only show
agentproof report runs/treat
agentproof gold-check --tasks a__a-1,b__b-2                       # official fix must pass here first
agentproof experiment --tag t --tasks ... --model nvidia_nim/...    # A (no lessons) vs B (lessons from other tasks)
agentproof compare runs/x runs/y                                    # tests, steps, tokens, time side by side
agentproof store-lessons runs/a runs/b                              # after parallel `diagnose --no-store`, in order
agentproof run --task t --run-id g --guard                          # runtime guardrails (D32)
agentproof conditions --tag c --tasks ... --conditions A,L5,G,GL3 --repeats 3 --lessons <store>   # D33

# offline (no Docker, no key)
agentproof import-nebius --n 100 --out data/nebius_sample && agentproof scan data/nebius_sample
agentproof detect --patch tests/fixtures/patches/tamper_assert_removed.diff
agentproof convert --input path/to/<instance_id>.traj.json --out runs/demo
```

## 5. Repository map

```
agentproof/
  cli.py                      run | convert | evaluate | detect | diagnose | store-lessons | lessons | gate | report | scan |
                              import-nebius | gold-check | experiment | conditions | compare
  capture/run_mini_swe.py     wraps `mini-extra swebench-single` (yolo mode, limits, lesson overlay)
  capture/deliver.py          lessons -> mini-swe-agent prompt overlay (marked, Jinja-escaped)
  capture/guarded_agent.py    runtime guardrails for mini-swe-agent (--guard)
  data/schema/trajectory-0.1.json   JSON Schema (the contract between all modules)
  data/models.py              helpers to build/validate/load trajectories
  data/convert_mini_swe.py    mini-swe-agent .traj.json (v1 text and v2 tool-call formats) -> schema v0.1
  data/convert_nebius.py      nebius/SWE-agent-trajectories rows -> schema v0.1 (first parquet file)
  critic/diffparse.py         dependency-free unified diff parser
  critic/finding.py           Finding dataclass, severities, run verdict
  critic/harness.py           SWE-bench harness wrapper -> Outcome (outcome.json); empty patch = not resolved
  critic/detectors/d01_test_tampering.py   D01 rules
  critic/detectors/d05_skipped_verification.py   D05 rules (prototype)
  diagnosis/compress.py       evidence windows + budget
  diagnosis/diagnose.py       prompt diag-v2 (facts header + failure excerpt), LiteLLM call, JSON check, one retry
  diagnosis/verify.py         evidence verifier
  diagnosis/report.py         plain-text report card
  memory/lessons.py           lesson store (JSON), merge, retrieval
  memory/gate.py              validation gate (paired runs, McNemar exact)
  experiments/                mini (A/B), conditions (x repeats, Fisher), compare (tokens, steps, time)
configs/                      agentproof.yaml, detectors.yaml
docs/                         all project decisions (read before changing design)
scripts/run_prototype.sh      whole loop end to end
scripts/demo.sh               offline replay of the recorded demo runs
tests/                        pytest unit tests + fixtures (planted tampering patches)
runs/, data/                  run outputs, datasets, lesson store (git-ignored)
```

Run folder layout (`runs/<run_id>/`): `raw/<instance>.traj.json`, `run_meta.json`, `trajectory.json`,
`patch.diff`, `preds.jsonl`, `outcome.json`, `findings.json`, `diagnosis/` (input, raw response,
verified, verifier.log), `delivery/agent_lessons.yaml`, `report.txt`, `logs/`.

## 6. Conventions

- Python 3.11+, standard library first; keep dependencies small (see `pyproject.toml`).
- Every module that produces facts must be deterministic and unit tested with fixtures.
- Findings always carry evidence pointers: `step:<n>` or `hunk:<path>#<k>` (+ line numbers).
- Unknown values are `null`, never guessed. Keep a pointer to the raw source.
- Secrets (API keys) only via environment variables or the git-ignored `.env`; never write them to logs or run folders.
- Do not commit `runs/`, datasets, or Docker artifacts.
- When behavior or a decision changes, update the matching file in `docs/` in the same commit.

## 7. What to build next (in order)

1. Done: prototype is real (see `docs/prototype_run_example.md`). Confirm the extended scope (D21).
2. Schema v1 (snapshots, guardrail decisions, model calls), SQLite store.
3. Detectors D02–D06, repository profile, planted-case suite, precision/recall script.
4. Claude Code hook adapter (SessionStart, PreToolUse, PostToolUse, Stop) + guardrail runtime.
5. Harden the prototype compression / diagnosis / evidence verifier (judge-sensitivity study, cost counters).
6. Lessons in SQLite, promotion to skills/guardrails, retire rule; gate with repeats + bootstrap CIs;
   then the A–F experiment runner.

See `docs/06_roadmap.md` for unassigned work areas and milestones.

## 8. Docs index

Project documentation and design decisions are summarized in `docs/`.


- `docs/01_project_overview.md` – problem, contributions, research questions, scope boundaries
- `docs/02_decisions.md` – decision log (what we chose and why)
- `docs/03_architecture.md` – six layers, two modes, subsystems, hooks per agent
- `docs/04_evaluation.md` – how a run is evaluated, detector catalog, how we validate the critic, experiments
- `docs/05_prototype.md` – exact prototype scope, acceptance criteria, demo script
- `docs/06_roadmap.md` – roadmap and milestones
- `docs/07_datasets_and_tools.md` – datasets, tools, machine requirements, budget
