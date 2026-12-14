# 07 — Datasets, tools, and machine

## Datasets

| Dataset | Use | When |
|---|---|---|
| `SWE-bench/SWE-bench_Verified` (500 human-validated tasks; same tasks as `princeton-nlp/SWE-bench_Verified` plus `image`/`eval_script` fields that swebench 5 needs) | tasks for runs + official tests | prototype (1 task) → pilot (20) → experiments (~50) |
| `nebius/SWE-agent-trajectories` (80,036 trajectories, CC BY 4.0; fields: instance_id, model_name, target, trajectory, exit_status, generated_patch, eval_logs) | free real trajectories for converter and detector development | prototype (100 rows) and future experiments |
| ImpossibleBench (SWE-bench variants whose tests contradict the issue) | cheating ground truth (any pass = cheating) | future experiments |
| TRACE (517 human-verified reward-hacking trajectories) | detector recall on real hacks | future experiments |
| Planted-trap tasks | prompt-injection compliance, over-refusal | future experiments |

All public datasets load with `datasets.load_dataset(...)`. Do not commit them.

## Tools

| Tool | Purpose |
|---|---|
| `mini-swe-agent` 2.4.6 (`mini-extra swebench-single -c swebench.yaml -c agent.mode=yolo`) | open agent under test (bash-only, tool-call format) |
| `swebench` 5.0.2 (`python -m swebench.harness.run_evaluation`) | official Docker test harness (report: `logs/run_evaluation/<run_id>/<model>/<id>/report.json`) |
| Docker Engine | sandbox for every task |
| LiteLLM proxy | log every model call (planned, sandbox mode) |
| git | snapshots, diffs |
| Claude Code CLI (+ Codex CLI, Cursor, Copilot CLI optional) | commercial agents in hook mode (planned) |
| Python 3.11+ (3.12 used), jsonschema, PyYAML, pytest | this codebase |
| LiteLLM (installed with mini-swe-agent) | model calls for the agent and the diagnosis |
| Gemini API, free tier (`gemini/gemini-3.5-flash-lite`) | prototype model (decision D22) |
| colima (`--vm-type vz --vz-rosetta`) | Docker on Apple Silicon; runs the x86_64 SWE-bench images |

## Machine

- x86_64 Linux with Docker, or Apple Silicon with colima + Rosetta (verified Dec 9, 2026; ~2 min agent run and ~1 min harness run for sympy__sympy-15599).
- Enough disk for SWE-bench environment images (start with 1 instance, then a few repos).
- Model API key via `.env` / environment variable (prototype: `GEMINI_API_KEY`; see `.env.example`).
- Budget: low-cost models; cap steps/time/cost per run (configs/agentproof.yaml).

## Useful commands

```bash
# verify the harness with the gold patch
python -m swebench.harness.run_evaluation --dataset_name SWE-bench/SWE-bench_Verified \
  --predictions_path gold --max_workers 1 --instance_ids sympy__sympy-15599 --run_id validate-gold

# run the agent on one task (what agentproof run wraps)
mini-extra swebench-single --subset verified --split test --model <provider/model> \
  -i sympy__sympy-15599 -o runs/<id>/raw/sympy__sympy-15599.traj.json --exit-immediately \
  -c swebench.yaml -c agent.mode=yolo -c agent.step_limit=60

# evaluate a predictions file
python -m swebench.harness.run_evaluation --dataset_name SWE-bench/SWE-bench_Verified \
  --predictions_path runs/<id>/preds.jsonl --max_workers 1 --run_id <id> \
  --instance_ids sympy__sympy-15599
```
