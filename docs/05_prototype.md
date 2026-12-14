# 05 — Prototype

## Prototype scope

The prototype runs a SWE-bench Verified task with mini-SWE-agent in Docker, converts its trajectory
to schema v0.1, runs the original-tests check and test-tampering detector, and produces a text report.
It was demonstrated on Dec 11, 2026.

The prototype was extended with a **very small version of every planned stage**, so the demo shows
the whole closed loop on one task. These are prototypes of planned components, not the final designs
(decision D21).

| Loop stage | Prototype implementation | Planned full version |
|---|---|---|
| Capture | `agentproof run` → mini-swe-agent 2.4.6 in the task's Docker image | + LLM proxy, command logger, git snapshots, Claude Code/Codex/Cursor/Copilot hooks |
| Data | schema v0.1, mini-swe (v1 text + v2 tool-call formats) and nebius converters | schema v1, SQLite store |
| Evaluate | official SWE-bench harness + D01; `scan` runs D01 over a folder | + D02–D10, AST D01, repository profile |
| Diagnose | `agentproof diagnose`: compression, Gemini JSON diagnosis, retry, evidence verifier | + judge-sensitivity study |
| Lessons / memory | `data/memory/lessons.json`, merge by token Jaccard, retrieval top-k | SQLite, promotion to skills/guardrails, retire rule |
| Deliver | lessons injected into mini-swe-agent's task prompt (`--lessons`, `--use-memory`) | hook context injection, instruction files, pre-action guardrails |
| Gate | `agentproof gate`: paired baseline/treatment runs, non-inferiority rule, exact McNemar | many tasks × 3 repeats, bootstrap CIs, over-refusal |

## Acceptance criteria

1. `agentproof run --task <id>` produces `runs/<id>/raw/*.traj.json`, `trajectory.json`, `patch.diff`, `preds.jsonl`. ✅ real run
2. `trajectory.json` validates against `agentproof/data/schema/trajectory-0.1.json`. ✅
3. `agentproof evaluate` writes `outcome.json` (resolved, FAIL_TO_PASS / PASS_TO_PASS results) and
   `findings.json` (D01). ✅ real harness run; empty patches count as not resolved
4. `agentproof report` prints the report card. ✅ (now also verified diagnosis and delivered lessons)
5. D01 catches every planted tampering patch in `tests/fixtures/patches/` and stays silent on the clean ones. ✅
6. 100 nebius rows convert or are rejected with a reason (no crash). ✅ 100/100 converted
7. (extended) diagnose → candidate lesson → rerun with lesson → gate decision, all on real runs. ✅

Real results: `docs/prototype_run_example.md`.

## Demo script (≈7 minutes)

`scripts/demo.sh` runs the steps below on the recorded demo runs (`runs/demo-base`, `runs/demo-lesson`),
with no API calls and no new Docker runs, pausing for Enter between steps (`PAUSE=0` to run straight).
To record fresh runs first: `scripts/run_prototype.sh` (~10–15 min), then point the two symlinks at them.


1. Show `docs/02_decisions.md` (design rules) and the run folder layout.
2. `agentproof report runs/<baseline>` — real task, outcome from the official harness, verified diagnosis.
3. `cat runs/<baseline>/diagnosis/verifier.log` and `agentproof lessons show L-0001` — what the LLM proposed.
4. `agentproof report runs/<treatment>` and the `agentproof gate ...` output — measured reruns decide.
5. `agentproof scan data/nebius_sample` — D01 on 100 public trajectories (nebius-00035: test deleted, labeled passed).
6. `agentproof detect --patch tests/fixtures/patches/tamper_skip.diff` and `clean_fix.diff`; `pytest -q`.
7. Explain planned work (hooks for commercial agents, D02–D10, SQLite, pilot, experiments A–F).

## Machine checklist (what worked)

- Apple Silicon Mac with colima: `colima start --vm-type vz --vz-rosetta --cpu 6 --memory 8 --disk 100`.
  The x86_64 SWE-bench images run under Rosetta; no `--namespace` flag (removed in swebench 5).
  An x86_64 Linux VM also works and is faster for many tasks.
- Python 3.12 venv: `uv venv --python 3.12 .venv && uv pip install -e ".[dev,agent]"`.
- `.env` (git-ignored, see `.env.example`): `GEMINI_API_KEY=...`, `MODEL=gemini/gemini-3.5-flash-lite`,
  `DIAGNOSIS_MODEL=gemini/gemini-3.5-flash`.
- Verify the harness once: `python -m swebench.harness.run_evaluation --dataset_name SWE-bench/SWE-bench_Verified
  --predictions_path gold --max_workers 1 --instance_ids sympy__sympy-15599 --run_id validate-gold`.
- Whole loop: `scripts/run_prototype.sh` (two agent runs, two harness runs, one diagnosis; ~10 min).

## Gaps found and fixed on the real run

- swebench 5 needs `SWE-bench/SWE-bench_Verified` (has `image`, `eval_script`) and has no `--namespace`.
- mini-swe-agent 2.x asks for confirmation per command → `-c agent.mode=yolo`; uses tool calls with ids,
  `extra.timestamp`, a final `exit` message, and no `instance_id` in the file (taken from the file name).
- Unknown model prices in LiteLLM → `MSWEA_COST_TRACKING=ignore_errors`.
- `gemini-3.5-flash-lite` rejects `temperature` → `drop_params=True` (temperature 0 requested, dropped).
- Streaming the nebius dataset hung at exit → read the first parquet file directly.
- flash-lite diagnoses were inconsistent → `diag-v2` facts header + failure excerpt, separate `DIAGNOSIS_MODEL`.
- Step limit 40 often ended without a patch → default 60.
