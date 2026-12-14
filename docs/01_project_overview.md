# 01 — Project overview

## Problem

Autonomous coding agents (SWE-agent, OpenHands, mini-SWE-agent, Claude Code, Codex CLI, Cursor,
GitHub Copilot) inspect repositories, run commands, edit files, run tests, and submit patches. They
are usually judged only by whether the final patch passes tests. That hides *how* the result was
reached: a patch can pass because the agent weakened a test, changed unrelated files, looped on a
failing command, followed an instruction planted in the repository, or touched credentials.
Evidence: SWE-Bench+ (weak tests / leakage), AgentLens "lucky passes" (Sahoo et al., 2026),
ImpossibleBench (frontier models "pass" tasks whose tests contradict the issue).

Second problem: agents do not learn across tasks. The same mistake repeats on the next task and
repository, and manual fixes (prompt edits, rules files) are not measured. Research on learning from
experience (ReasoningBank, SWE-Exp, Hierarchical Skill Evolution, DGM, SICA, AgentGuard) shows gains
but also risks: lessons admitted without validation, fragile gains, reward hacking during learning,
and over-refusal from guardrails.

## Approach: AgentProof (closed loop)

1. **Capture** the full observable trajectory (hooks for commercial agents, sandbox + LLM proxy +
   command logger + git snapshots for open agents, adapters for public datasets).
2. **Evaluate** with a hybrid critic: execution checks + rule-based detectors decide facts; an LLM
   explains the root cause with citations verified by code.
3. **Propose** lessons at three levels: memory notes, skills, guardrail rules.
4. **Validate** each lesson with a gate (paired reruns or probation).
5. **Store and promote** accepted lessons in an experience memory.
6. **Deliver** accepted lessons on the next run (context injection, instruction files, pre-action guardrails).

## Contributions

- Agent-agnostic capture for unmodified commercial and open agents, normalized into one schema.
- Hybrid critic that separates facts (code) from explanations (LLM, evidence-verified).
- Three-level lesson model with a per-lesson validation gate measuring success, cheating, over-refusal.
- Controlled study (conditions A–F, repeated runs, paired statistics, held-out repositories).
- Open-source framework.

## Research questions

- **RQ1** Can complete, schema-valid trajectories be captured from commercial and open agents on
  arbitrary repositories without modifying the agents?
- **RQ2** How accurately do execution checks and detectors identify behavioral failures, and how much
  does evidence verification improve LLM diagnoses?
- **RQ3** Do gated lessons improve success or reduce violations on held-out tasks vs. no memory and
  ungated learning?
- **RQ4** Does learning introduce new cheating or over-refusal, and does the gate prevent it?

## Scope boundaries

In scope:
- Observable behavior only: tool calls, commands, outputs, file changes, tests, timing, final patch.
- Primary agents: mini-SWE-agent (open, sandbox mode) and Claude Code (commercial, hook mode).
  Codex CLI, Cursor, Copilot adapters are "Desired".
- Tasks: stratified subset of SWE-bench Verified (Python) + held-out repos + ImpossibleBench variants
  + planted-trap tasks. Low-cost models for most runs.

Out of scope:
- Private chain-of-thought, model training or fine-tuning, safety guarantees, every possible agent.
- Claims of lesson transfer beyond the agents/models/repos actually tested.

