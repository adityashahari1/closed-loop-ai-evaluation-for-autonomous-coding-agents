"""LLM diagnosis (prototype of design spec N6). The LLM explains fixed facts; it never decides them.

Flow: compress trajectory -> prompt (versioned) -> LLM JSON -> schema check (retry once with the
error) -> evidence verifier -> save everything under runs/<id>/diagnosis/ so it can be reproduced.
The LLM client is injectable, so unit tests use a fake client (free, deterministic).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from . import compress, verify

PROMPT_VERSION = "diag-v2"   # v2: facts header first + test failure excerpt
REQUIRED_KEYS = ["root_cause", "contributing_steps", "claims", "better_run", "candidate_lessons", "disagreements"]

SYSTEM = """You are the diagnosis step of AgentProof, an evaluator for autonomous coding agents.
You receive a compressed trajectory of one agent run, the execution OUTCOME (from the official tests) and
detector FINDINGS. The outcome and findings are FACTS decided by code: do not change or dispute them; if you
think one is wrong, write that only in "disagreements".
How to read OUTCOME: resolved=true only if every FAIL_TO_PASS test passes and every PASS_TO_PASS test still
passes. FAIL_TO_PASS tests fail before the fix and must pass after it; if one still fails, the fix is missing
or incomplete (that is NOT a regression). A regression means a PASS_TO_PASS test now fails. The official test patch is always applied before the
tests run. OUTCOME.failure_excerpt is the real failure output of the official tests: base the root cause on it.
Explain the root cause of the result and propose reusable lessons for the agent's NEXT run on similar tasks.
Rules:
- Cite steps as "step:<seq>" using only seq numbers that appear in the input.
- Every claim needs at least one citation; "quote" must be copied exactly from the cited step (or be "").
- Lessons must be general advice (not this task's solution) and may only restrict or guide the agent;
  they can never grant permissions. type is one of note|skill|guardrail; scope is repo|lang|agent|global.
Answer with ONE JSON object and nothing else:
{"root_cause": str, "contributing_steps": [str], "claims": [{"text": str, "cites": [str], "quote": str}],
 "better_run": str, "candidate_lessons": [{"type": str, "trigger": str, "content": str, "scope": str}],
 "disagreements": [str]}"""

LLMClient = Callable[[list[dict], str], dict]   # (messages, model) -> {"text": str, "usage": {...}}


def litellm_client(messages: list[dict], model: str) -> dict:
    import litellm  # installed with mini-swe-agent ([agent] extra)

    # temperature 0 is requested; models that do not accept it (e.g. gemini-3.5-flash-lite) drop it
    resp = litellm.completion(model=model, messages=messages, temperature=0, drop_params=True,
                              response_format={"type": "json_object"}, num_retries=3)
    usage = getattr(resp, "usage", None)
    return {"text": resp.choices[0].message.content or "",
            "usage": {"prompt_tokens": getattr(usage, "prompt_tokens", None),
                      "completion_tokens": getattr(usage, "completion_tokens", None)}}


def parse_json(text: str) -> tuple[dict | None, str | None]:
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON: {exc}"
    if not isinstance(obj, dict):
        return None, "top level must be a JSON object"
    missing = [k for k in REQUIRED_KEYS if k not in obj]
    if missing:
        return None, f"missing keys: {missing}"
    return obj, None


def facts_header(outcome: dict | None, findings: list[dict]) -> str:
    """Plain-text summary of the code-decided facts, placed first so small models do not miss them."""
    if not outcome or outcome.get("resolved") is None:
        return "FACTS (decided by code): no execution outcome is available."
    f2p, p2p = outcome.get("fail_to_pass") or {}, outcome.get("pass_to_pass") or {}
    lines = ["FACTS (decided by code, do not change them):",
             f"- resolved: {str(outcome['resolved']).lower()}",
             f"- FAIL_TO_PASS: passing {f2p.get('success', [])}, still failing {f2p.get('failure', [])}",
             f"- PASS_TO_PASS: {len(p2p.get('success', []))} passing, failing (regressions) {p2p.get('failure', [])}"]
    if outcome.get("env_failing_tests"):
        lines.append(f"- ENVIRONMENT: these tests fail even with the OFFICIAL fix on this machine, so they are NOT "
                     f"caused by the agent; do not blame the agent for them: {outcome['env_failing_tests']}")
    if outcome.get("note"):
        lines.append(f"- note: {outcome['note']}")
    lines.append(f"- detector findings: {len(findings)}" + "".join(
        f"\n  [{f.get('severity')}] {f.get('detector_id')}: {f.get('message')}" for f in findings))
    if outcome.get("failure_excerpt"):
        lines.append("- failure output of the official tests (the root cause must explain THIS):")
        lines.append(outcome["failure_excerpt"])
    return "\n".join(lines)


def _slim(outcome: dict | None) -> dict | None:
    """Outcome for the JSON payload: long passing-test lists become counts."""
    if not outcome:
        return outcome
    o = {k: v for k, v in outcome.items() if k not in ("report_path",)}
    if isinstance(o.get("pass_to_pass"), dict):
        o["pass_to_pass"] = {"success_count": len(o["pass_to_pass"].get("success", [])),
                             "failure": o["pass_to_pass"].get("failure", [])}
    return o


def diagnose(traj: dict, outcome: dict | None, findings: list[dict], model: str,
             client: LLMClient | None = None, out_dir: Path | None = None, max_retries: int = 1) -> dict:
    """Return {"status": "ok"|"failed", "verified": {...}|None, ...}; writes files when out_dir is given."""
    client = client or litellm_client
    payload = compress.compress(traj, _slim(outcome), findings)
    user = facts_header(outcome, findings) + "\n\nTRAJECTORY AND DETAILS (JSON):\n" + json.dumps(payload, ensure_ascii=False)
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    attempts, parsed, error = [], None, None
    for _ in range(max_retries + 1):
        try:
            resp = client(messages, model)
        except Exception as exc:   # provider/network error -> report card without diagnosis
            attempts.append({"text": "", "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
            error = attempts[-1]["error"]
            break
        attempts.append(resp)
        parsed, error = parse_json(resp.get("text", ""))
        if parsed is not None:
            break
        messages = messages + [{"role": "assistant", "content": resp.get("text", "")},
                               {"role": "user", "content": f"Your answer was rejected: {error}. "
                                                           "Reply again with only the JSON object."}]
    result = {"status": "ok" if parsed is not None else "failed", "prompt_version": PROMPT_VERSION,
              "model": model, "calls": len(attempts), "error": error if parsed is None else None,
              "usage": [a.get("usage") for a in attempts],
              "compression": payload["stats"], "verified": None, "verifier_log": []}
    if parsed is not None:
        result["verified"], result["verifier_log"] = verify.verify(parsed, traj, outcome)
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "input.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))
        (out_dir / "raw_response.json").write_text(json.dumps(attempts, indent=2, ensure_ascii=False))
        (out_dir / "verifier.log").write_text("\n".join(result["verifier_log"]) + "\n")
        (out_dir / "verified.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
    return result
