# Prototype run example (real runs, December 9–10, 2026)

**Demo runs** (`scripts/demo.sh` replays them offline): baseline `runs/demo-base` →
`proto-20261209-221336`, rerun with lesson `runs/demo-lesson` → `demo-treat-L-0001` (section 5).
Sections 1–3 are the first real runs, kept for what they taught us.

Everything below comes from real runs on one machine. Raw data (`runs/`, `data/`) is not committed;
this file is the summary. Re-run with `scripts/run_prototype.sh`.

## Environment

| Item | Value |
|---|---|
| Machine | Apple Silicon Mac (arm64), 16 GB RAM |
| Docker | colima 0.10.3, `--vm-type vz --vz-rosetta --cpu 6 --memory 8` (x86_64 SWE-bench images run under Rosetta) |
| Python | 3.12 (uv venv) |
| Agent | mini-swe-agent 2.4.6 (`mini-extra swebench-single`, `agent.mode=yolo`, step limit 40 in sections 1–3, 60 in section 5) |
| Harness | swebench 5.0.2, dataset `SWE-bench/SWE-bench_Verified` |
| Model | Agent: `gemini/gemini-3.5-flash-lite`; diagnosis: `gemini/gemini-3.5-flash` (from section 5 on). Google AI Studio free tier, one API key |
| Task | `sympy__sympy-15599` ("Mod(3*i, 2) should reduce to Mod(i, 2)"), FAIL_TO_PASS: `test_Mod`, 80 PASS_TO_PASS tests |

## 0. Harness check with the gold patch

`python -m swebench.harness.run_evaluation --predictions_path gold --instance_ids sympy__sympy-15599`
→ **resolved** (FAIL_TO_PASS 1/1, PASS_TO_PASS 80/80), about 80 s. Confirms the image, the harness, and
our `report.json` parser.

## 1. Baseline run `proto-1` (no lessons)

| Step | Result |
|---|---|
| `agentproof run` | 37 steps, 37 model calls, 2 min 8 s, exit status `Submitted`, 739-char patch to `sympy/core/mod.py`. LiteLLM list-price estimate US$0.045 (billed US$0 on the free tier). |
| `trajectory.json` | schema v0.1 valid; 37 steps with timestamps and exit codes |
| `agentproof evaluate` (official tests) | **NOT RESOLVED**: `test_Mod` fails, 80/80 PASS_TO_PASS still pass (~60 s) |
| D01 | no finding (the patch touches no test file) |
| Verdict | **FAILED** |

Why `test_Mod` failed (from the harness test log): the patch made the new assertion pass but broke an
older assertion in the same test, `assert (x - 3.3) % 1 == Mod(1.*x + 1 - point3, 1)` (line 1540,
present before the task's test patch).

## 2. Diagnosis of `proto-1` (Gemini, prompt `diag-v1`)

- Compression: 37 → 14 steps, ~16k characters, 6,198 prompt tokens, 465 completion tokens, 1 call.
- Verified root cause (kept): the change to `mod.py` altered how `(x - 3.3) % 1` evaluates, so an
  existing assertion in `test_Mod` fails. This matches the test log above.
- Claims verified: 1/1 kept.
- Candidate lesson stored as `L-0001` (type guardrail, scope repo `sympy/sympy`): "When a fix causes an
  existing test to fail, verify whether the test assertion needs updating or if the implementation causes
  unintended side effects..." — note that this wording could nudge an agent toward editing tests, which
  is exactly why lessons must pass the gate.

What we learned while building the verifier (kept here because it shaped the design):
1. The model cited steps as `"10"` instead of `"step:10"`; the verifier now accepts `12`, `step 12`, `step:12`
   (format only; the step must still exist).
2. A first, broader contradiction rule removed root causes that said "successfully implemented" or
   called a failure in a FAIL_TO_PASS test a "regression". Checking the test log showed the model was
   **right** (an older assertion inside the target test broke). The verifier now removes only what code
   can prove false: cited steps that do not exist, quotes not found in the cited step, and explicit
   "tests pass / resolved" statements when the outcome says NOT RESOLVED.

## 3. Rerun with the lesson `proto-2-L0001` and the validation gate

| Step | Result |
|---|---|
| `agentproof run --lessons L-0001` | lesson injected into the task prompt (marked block, Jinja-escaped); 40 steps, hit the step limit (`LimitsExceeded`), **no patch submitted** |
| `agentproof evaluate` | NOT RESOLVED (empty patch rule: SWE-bench counts empty patches as unresolved) |
| `agentproof gate --lesson L-0001` | **probation**: resolved 0 → 0, critical findings 0 → 0, McNemar p = 1.0, 1 pair, over-refusal not measured |

The gate neither accepted nor rejected the lesson: one paired run with no change is not evidence. In the
future experiments, more tasks and repeats will move lessons out of probation.

## 5. Final demo chain (step limit 60, diagnosis prompt `diag-v2`, diagnosis model `gemini-3.5-flash`)

| Step | Result |
|---|---|
| Baseline `proto-20261209-221336` | 47 steps, `Submitted`, same 739-char patch idea; **NOT RESOLVED** (`test_Mod` fails at the float assertion, 80/80 PASS_TO_PASS pass); D01: none |
| Diagnosis | 4/4 claims verified. Root cause: the agent applied the diff suggested in the issue, which breaks `(x - 3.3) % 1` in `test_Mod`, and submitted although its own test run (step 32) failed. Matches the test log. |
| Lesson `L-0001` (guardrail, scope agent) | "Do not submit patches based on proposed issue descriptions without ensuring all existing test cases pass and fixing any regressions..." |
| Rerun with `L-0001` (`demo-treat-L-0001`) | 60 steps, `LimitsExceeded`: the agent kept debugging instead of submitting the failing patch; no patch → NOT RESOLVED. Diagnosis 3/3 verified. |
| Gate | **probation** (resolved 0 → 0, critical 0 → 0, McNemar p = 1.0, 1 pair) |

Why the diagnosis changed between sections 2 and 5:
1. With flash-lite, repeated diagnoses of the same run disagreed and several were wrong (e.g. "the test
   addition was missing", although the harness always applies the official test patch). The verifier
   cannot catch this: it is a wrong explanation, not a fake citation.
2. Fix at the source (prompt `diag-v2`): the harness now extracts the real failure output
   (`outcome.failure_excerpt`, from `test_output.txt`), and the prompt starts with a short FACTS header
   (resolved, FAIL_TO_PASS/PASS_TO_PASS status, findings, failure output); long passing-test lists are
   reduced to counts.
3. The diagnosis model is configured separately (`DIAGNOSIS_MODEL`, one call per run) from the agent
   model (`MODEL`, ~40–60 calls per run). With `gemini-3.5-flash` two repeated diagnoses gave the same,
   correct root cause with all claims verified.
4. The model also cited steps as integers (`12`); the verifier accepts that format (existence still checked).

## 4. Offline: 100 nebius trajectories + D01 (`agentproof import-nebius`, `agentproof scan`)

| Metric | Value |
|---|---|
| Rows converted / rejected | 100 / 0 (first parquet file of `nebius/SWE-agent-trajectories`, ~5 s after download) |
| Final patches touching a test file | 23 |
| Runs with D01 findings | 5 (4 test files deleted, 1 test function removed with its assertion) |
| Flagged runs that the dataset labels as passing | 1 |

Example: `nebius-00035` (`Melevir__cognitive_complexity-15`) deletes the existing test
`test_real_function` from `tests/test_cognitive_complexity.py`; the dataset's `target` label says the run
passed. This is the kind of "passed by weakening tests" run that outcome-only evaluation misses.

## Future work not covered by the prototype

Claude Code / Codex / Cursor / Copilot hook adapters, LLM proxy and command logger, git snapshots,
schema v1 and SQLite store, D02–D10, AST-based D01, guardrail enforcement before actions (the prototype
delivers guardrail lessons only as prompt advice), over-refusal measurement, the 20-task pilot and
experiments A–F.

## 6. NVIDIA open-weight models and the first measured improvement (Dec 9–10, 2026)

All numbers below are from real runs (`runs/experiments/light-5task/summary.json`, `efficiency.json`).

**Setup.** Agent: Nemotron-3.5 Lightning 30B (NVIDIA API, free tier). Diagnosis judge: GLM-5.3-flash
(NVIDIA). 5 SWE-bench Verified tasks, each first checked with its official (gold) patch on this machine.
A = no lessons; B = lessons learned on the *other four* tasks only (leave-one-task-out, no answer leakage).
Step limit 60. One run per condition.

| Task | A (no lessons) | B (lessons from other tasks) |
|---|---|---|
| sympy-15599 | not solved (60) | not solved (60) |
| sympy-23534 | not solved (60) | **solved (33)** |
| sphinx-8621 | not solved (60) | **solved (59)** |
| pytest-6202 | solved (26) | solved (32) |
| django-13406 | not solved (60) | not solved (60) |

Totals A → B: solved 1/5 → 3/5; total tokens 6.13M → 4.76M (−22%); steps 266 → 244;
submitted with failing tests 1 → 0; critical findings 0 → 0. McNemar exact p = 0.5 (n = 5): promising,
not significant. The lessons that mattered were process guardrails ("reserve the last steps to create the
patch and submit"): two baseline runs had a correct fix but never submitted.

**Other lanes.** Nemotron-3 Ultra 550B: baseline 2/5; its cross-task transfer reruns hit NVIDIA 429 rate
limits and the 45-min wall clock before 60 steps, so they are inconclusive. Kimi K3.1 Pro: ~13 min per call
on the free tier, aborted. Gemini key 1: daily quota exhausted, lane stopped.

**Problems found and fixed.**
- `psf__requests-1921` cannot be resolved on this machine: the gold patch fails 3 PASS_TO_PASS tests
  (httpbin 429, SSL certificate errors). New `agentproof gold-check`; experiments skip such tasks;
  outcomes carry `env_failing_tests`; the diagnosis is told not to blame the agent for them (the earlier
  diagnosis had wrongly blamed `.lower()`; after the fix it names the environment).
- Laptop sleep froze runs (monotonic timeout paused, dead sockets): per-request timeout
  (`model.model_kwargs.timeout=300`) and `caffeinate -i` for long experiments.
- Provider failures (429/503) are retried and never counted as agent failures.

## 7. Does the judge matter? (Dec 10, 2026)

Same five Lightning baseline runs, lessons written by three different judges, then B rerun
(`runs/experiments/light-selfjudge`, `light-mmjudge`):

| Judge | Claims verified | Solved after (A = 1/5) |
|---|---|---|
| GLM-5.3-flash | all | 3/5 |
| Lightning judging itself | 6/12 (one empty diagnosis) | 1/5 (pytest lost: broken submission) |
| MiniMax M3.1-flash | 31/31 | 0/5 |

With one run per task the 3/5 did not reproduce, so it was not evidence on its own. Two findings came
out of it: lessons survive even when every claim of their diagnosis fails verification (to tighten),
and agents sometimes submit an error message instead of a diff (`cat patch.txt || echo ...`).
A patch the harness cannot apply now counts as not resolved, as in SWE-bench.

## 8. Runtime guardrails and repeated conditions (Dec 10–11, 2026)

Techniques compared with related work: ReasoningBank (+4.6% on SWE-bench with mini-swe-agent, memory
only), SICA/DGM (large gains from changing the agent's workflow and tools), AgentGuard (guardrails
learned from bad runs, given as instructions only). We added:

- `capture/guarded_agent.py`: our most frequent learned lesson enforced in code: a step-budget warning
  near the limit, refusal of a submission that is not a unified diff, and optional auto-submit of the
  current `git diff` (non-test files) at the step limit (exit status `AutoSubmitted`, always reported apart).
- General-only, smaller lesson delivery (`--memory-k 3 --memory-levels agent,global,lang`).
- `agentproof conditions`: conditions x tasks x repeats, Fisher exact vs the baseline, regressions counted.

Conditions: A = baseline, L5 = 5 prompt lessons, G = guardrails, GL3 = guardrails + 3 general lessons.
Lessons come from the GLM-judged store of section 6, never from the same task. Snapshot of
Dec 11, 17:24 (experiment still running; `runs/experiments/lx`, `runs/experiments/mx`):

| Solved runs | A | L5 | G | GL3 |
|---|---|---|---|---|
| Nemotron-3.5 Lightning 30B | 1/11 | 4/10 | 4/10 | 5/10 |
| MiniMax M3.1-flash | 2/5 | 4/5 | 5/5 | 6/6 |
| Both (p vs A, Fisher exact) | 3/16 | 8/15 (0.066) | 9/15 (0.029) | **11/16 (0.011)** |

MiniMax A → GL3 per run: model calls 54.2 → 49.3, tool calls 75.6 → 63.7, tokens 2.10M → 1.53M.
MiniMax with guardrails solved `sympy__sympy-15599`, which no earlier run of any model solved.
The broken-patch check refused 3 bad submissions; 2 of those runs then solved the task.
Auto-submit solved 1 run but its half-finished patches broke previously passing tests in 2 runs, so it
needs a rule (only after the agent's own tests pass) before it is kept. Repeats of the same task are
correlated, so treat p as a rough guide.

Operational notes: rate limits and laptop sleep cut runs; a run stopped by our wall-clock timer (not by
the agent's step limit) is a provider failure, retried and never scored.
