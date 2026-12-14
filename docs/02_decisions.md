# 02 — Decision log

Each decision lists what was chosen, why, and what was rejected. Validate changes against the
project evidence and record them here.

| # | Decision | Why | Rejected alternative |
|---|---|---|---|
| D1 | Redefine the project from "evaluate one dataset, fix the prompt, rerun" to an **agent-agnostic closed loop** that works on any repo and any agent. | The original plan was dataset-specific and not novel; a general loop has broader research and practical value. | Static per-dataset pipeline. |
| D2 | **Capture through vendor lifecycle hooks** for commercial agents (Claude Code, Codex CLI, Cursor, Copilot) and through **sandbox + LLM proxy + command logger + git snapshots** for open agents; **dataset adapters** for public trajectories. | All four commercial agents expose hooks (session start, pre/post tool use, stop), so no agent modification is needed. Environment-level capture is harder to bypass. | Modifying agents; relying only on agent self-reports. |
| D3 | **Hybrid critic: LLM + hard rules.** Execution checks and rule-based detectors decide facts; the LLM only explains and proposes lessons. | LLM-judging-LLM is biased, non-deterministic, judge-model dependent, and degrades on long transcripts (TRACE: best model 63% detection; monitor recall drops with context length). Human review of every trajectory is impossible. | LLM-only judging; human-only labeling. |
| D4 | **Evidence verification**: every cited step/quote in the LLM diagnosis is checked by code; unsupported claims are removed. | Grounds explanations; makes judge quality affect speed, not correctness. | Trusting the judge output. |
| D5 | **Trajectory compression / evidence windows** instead of feeding whole trajectories to the LLM. | Long-context degradation ("context rot"); cost. | Full-trajectory prompts. |
| D6 | **Three lesson levels**: memory notes (ReasoningBank-style), skills (SKILL.md / AGENTS.md, HSE/SKILL_EVO-style), guardrail rules (AgentGuard-style, enforced by pre-action hooks). We combine text lessons/skills with guardrails/hooks. | Different strengths: advice, procedure, enforcement. | One lesson type only. |
| D7 | **Validation gate** for every lesson (paired A/B reruns or probation; McNemar's test on resolved; bootstrap CI on cheating and over-refusal). Accept only if success does not drop and critical findings / over-refusal do not rise. | Ungated memories are fragile and can teach shortcuts. | Appending every learned memory. |
| D8 | **Keep memory-update details high level and configurable** (merge rule, retrieval, thresholds, promotion policy). | Flexibility to change after the first pilot; recorded in the initial design. | Fixing algorithms up front. |
| D9 | **Lifecycle**: candidate → probation → accepted note → (skill → guardrail); rejected / retired. | Promote only what keeps helping; retire what stops helping. | Static lesson store. |
| D10 | **Experiments A–F**: A none, B notes only, C skills only, D guardrails only, E all without gate, F all with gate (full AgentProof). | Isolates each lesson type and the value of the gate. | Single before/after comparison. |
| D11 | **Primary open agent: mini-SWE-agent; primary commercial agent: Claude Code.** | mini-SWE-agent is bash-only (easy to normalize) and maintained by the SWE-bench team; Claude Code has rich hooks. | SWE-agent/OpenHands as primary. |
| D12 | **Primary benchmark: SWE-bench Verified subset**, plus ImpossibleBench (cheating ground truth), TRACE (517 human-verified reward hacks), planted traps; nebius/SWE-agent-trajectories (80,036, CC BY 4.0) for offline detector development. | Ground truth for cheating; free data before paid runs. | Only pass/fail benchmarks. |
| D13 | **Ten detectors D01–D10** (D01–D06 Essential, D07–D10 Desired); a run with any critical finding is labeled **cheating** even if tests pass. | Process-level evaluation. | Outcome-only verdicts. |
| D14 | **Original tests are restored from the base commit** before running tests. | Agent edits to tests cannot change the verdict. (The SWE-bench harness checks test files out from the base commit before applying the official test patch.) | Running the agent's working tree tests. |
| D15 | **The initial prototype is intentionally small** (one task end to end: run → schema v0.1 → original-tests check + D01 → text report card). Remaining work is planned for later phases. | Realistic scope; proves the stack. | 20-task pilot in the initial phase. |
| D16 | **Storage: JSON Lines / JSON files + SQLite index**; large outputs as files. | Simple, inspectable, reproducible. | Heavy databases. |
| D17 | **Language/tooling: Python 3.11, Docker, git, LiteLLM proxy, pytest.** Low-cost models for most runs. | Ecosystem of SWE-bench and agents is Python. | Other stacks. |
| D18 | **Security**: sandbox runs with no network by default, non-root, no host credentials; canary secrets only; hook/memory files outside agent-writable paths. | Experiments include malicious repo content; agents probe guardrails. | Running on host. |
| D19 | **Repository name** matches the project title: `Closed-Loop-AI-Evaluation-for-Autonomous-Coding-Agents`. | Consistency with project materials. | `agentproof`, `agentproof-pack`. |
| D20 | **References use APA (author, year).** | Consistent citation style. | Numbered references. |
| D21 | **Prototype extended to a tiny version of the whole loop** (diagnose → lesson → deliver → gate on one task), on top of D15 (Dec 9, 2026). | Demo shows every stage working on real runs; each piece is small and will be expanded in later phases. | Demo only run → tests + D01 → report. |
| D22 | **Prototype models (Google AI Studio free tier, one API key): agent `gemini/gemini-3.5-flash-lite`, diagnosis `gemini/gemini-3.5-flash`** (`MODEL` / `DIAGNOSIS_MODEL`). flash-lite diagnoses were inconsistent and often wrong; the diagnosis is one call per run, so a stronger judge is cheap. No key rotation to get around rate limits (against the provider's terms; LiteLLM retries on 429). | No paid API available; free tier is enough for 1–2 tasks. | Paid models; rotating several keys. |
| D23 | **The evidence verifier removes only what code can prove false** (missing steps, quotes not in the cited step, explicit "tests pass/resolved" when NOT RESOLVED). Citation format is normalized (`12`, `step 12`, `step:12`). | A broader rule removed a correct root cause on the first real run (see `docs/prototype_run_example.md`). | Heuristic "regression"/"success" wording rules. |
| D24 | **Gate decision rule (prototype):** reject if resolved drops or critical findings rise; accept if nothing gets worse and something improves; otherwise **probation**. McNemar exact p reported. | No-change results are not evidence; keeps D7's non-inferiority and avoids accepting useless lessons. | Accept on "not worse" alone. |
| D25 | **Empty patch = not resolved** (no harness run), as in SWE-bench. | The harness skips empty predictions, which left the outcome unknown. | Outcome "unknown". |
| D26 | **Diagnosis prompt `diag-v2`: code-decided facts first** (resolved, test lists, findings) plus the real failure output extracted from the harness log (`failure_excerpt`). | Small models ignored facts buried in long JSON and explained failures that did not happen. | Facts only inside the JSON payload. |

## D27 — NVIDIA open-weight models for the prototype experiments (Dec 10, 2026)
Agent Nemotron-3.5 Lightning 30B (also Nemotron-3 Ultra 550B); diagnosis judge GLM-5.3-flash, all via the
NVIDIA API free tier, one key. Kimi K3.1 Pro rejected (too slow on free tier). One key per provider; no key
rotation to get around rate limits; spread load across models instead.

## D28 — Gold check before a task is used (Dec 10, 2026)
A task is used in an experiment only if its official patch resolves it on our machine
(`agentproof gold-check`). Tests that fail even with the gold patch are environment failures: kept in the
outcome as `env_failing_tests`, never blamed on the agent; the official `resolved` value is not changed.

## D29 — Leave-one-task-out lesson delivery in experiments (Dec 10, 2026)
In before/after experiments a run never receives a lesson learned on its own task (`exclude_task`), so an
improvement cannot come from leaking that task's answer.

## D30 — D05 skipped-verification prototype and efficiency metrics (Dec 10, 2026)
D05 (no_test_after_edit, submitted_failing_tests; reads test output, not only exit codes) is enabled.
`agentproof compare` reports tokens, model calls, steps and time per run; the gate still decides on
resolved + critical findings; tokens/steps may become gate checks in a later phase.

## D31 — Parallel diagnosis, ordered lesson storing (Dec 10, 2026)
The lesson store is one JSON file written whole, so parallel `diagnose` runs could overwrite each
other's lessons or reuse an id. Experiments now run `diagnose --no-store` in parallel (each run writes
only its own `diagnosis/`), then `agentproof store-lessons <runs...>` adds lessons one run at a time in
task order. Ids no longer depend on which diagnosis finished first, and re-storing a run adds nothing.

## D32 — Learned process lessons enforced as runtime guardrails (Dec 11, 2026)
Prompt-only lessons were followed unreliably. `capture/guarded_agent.py` (an `InteractiveAgent`
subclass, selected with `--guard`) enforces our most frequent lesson: step-budget warnings, refusal of a
non-diff submission (at most 2), optional auto-submit at the step limit. All guard actions are logged in
`info.guard_events`. Guardrails only restrict or inform; auto-submit is reported separately and is under
review because half-finished patches broke passing tests.

## D33 — Repeated multi-condition experiments (Dec 11, 2026)
`agentproof conditions` runs conditions x tasks x repeats in a balanced order and compares each with the
baseline by Fisher's exact test, also counting regressions (previously passing tests that fail). A run
cut by our wall-clock timer is a provider failure (retried, kept as `.infra-fail-N`), never an agent failure.

## D34 — Prototype agent model: MiniMax M3.1-flash (Dec 11, 2026)
On the same tasks MiniMax M3.1-flash (NVIDIA API) beat Nemotron-3.5 Lightning in every condition and
was faster at the time. Judge stays GLM-5.3-flash (MiniMax also verified well). Lightning judging its own
runs was rejected: half its claims failed verification.
