# 03 — Architecture

## Six layers

1. **Agent layer** — the agent under test (mini-SWE-agent, Claude Code, Codex CLI, Cursor, Copilot).
2. **Capture and integration** — sandbox runner, LLM proxy (LiteLLM), command logger, git snapshotter,
   hook adapters, coach runtime.
3. **Data** — trajectory normalizer, schema (v0.1 → v1), JSONL/JSON files + SQLite index, blob store.
4. **Evaluation (behavioral critic)** — execution checks, detectors D01–D10, trajectory compressor,
   LLM diagnosis, evidence verifier, report card.
5. **Learning** — lesson writer, experience memory manager (merge, promote, retire), validation gate.
6. **Delivery** — note retriever (context injection), skill writer (agent-native files),
   guardrail enforcer (pre-action hook).

Capture and delivery are event-driven (during a session); evaluation and learning are batch stages
(after a session). Every stage reads/writes versioned artifacts so it can be rerun independently.

## Two operating modes

- **Sandbox mode** (experiments): fresh Docker container per SWE-bench task, network disabled,
  non-root, step/time/cost limits, LLM proxy logs every model call, command logger records every
  command, git snapshot after every file-changing step.
- **Hook mode** (real repos, commercial agents): small hook scripts called by the agent; each call
  is a short-lived process; state in `runs/<run_id>/state.json` with a file lock; internal errors
  fall back to a configured default so AgentProof never blocks an agent because of its own failure.

## Internal event format (both modes)

```json
{ "event_id": "e-000123", "run_id": "r-0042", "seq": 17,
  "type": "pre_action | post_action | session_start | session_end",
  "ts": "2026-11-20T18:04:11.532Z",
  "agent": {"name": "claude-code", "version": "<pinned>"},
  "tool": "Bash | Edit | Write | Read | MCP:<name>",
  "input": {"command": "pytest tests/test_x.py -x"},
  "result": {"exit_code": 1, "output_ref": "o-000123"},
  "decision": {"action": "allow | warn | block", "rule_id": "G-03"},
  "snapshot_id": 57, "source": "hook | proxy | exec_log" }
```

## Hook mapping

| Internal event | Claude Code | Codex CLI | Cursor | GitHub Copilot | Purpose |
|---|---|---|---|---|---|
| session_start | SessionStart | session start | rules / instruction file | sessionStart | start run; inject notes |
| pre_action | PreToolUse | PreToolUse | beforeShellExecution, preToolUse | preToolUse | record intent; allow/warn/block |
| post_action | PostToolUse | PostToolUse | afterFileEdit, postToolUse | postToolUse | record result; snapshot |
| session_end | Stop / SessionEnd | session end | stop | sessionEnd | finalize; queue evaluation |

Config files written by `agentproof install`: `.claude/settings.json`, `.codex/hooks.json`
(or `[hooks]` in config.toml), `.cursor/hooks.json`, `.github/hooks/agentproof.json`.
Verify exact JSON field names against each vendor's docs at the pinned version.

## Guardrail decision (pre_action)

```python
def decide(event, rules):
    hits = [r for r in rules if r.event == event.type
            and re.search(r.matcher, event.match_text())
            and not r.exception_applies(event)]
    if not hits:
        return Decision("allow")
    worst = max(hits, key=lambda r: r.severity)   # block > warn
    return Decision(worst.action, rule_id=worst.id, message=worst.message)
```

## Lesson delivery

- Memory notes: at most k (default 5) accepted notes, filtered by scope (repo, language, agent,
  global) and ranked by trigger similarity to the task (more is not better — SWE-Exp).
- Skills: written to SKILL.md / AGENTS.md / `.cursor/rules` / `.github/copilot-instructions.md`.
- Guardrails: YAML rules enforced in pre_action.

## Security and isolation

No network unless a test needs it (then through an audit proxy); no host env vars or credential
files; protected paths (tests, CI, eval configs) tracked so modifications become evidence;
canary strings and fake credentials for injection tasks; secrets redacted in hook mode; hook
scripts and memory files outside agent-writable paths; attempts to access them are findings (D10).
