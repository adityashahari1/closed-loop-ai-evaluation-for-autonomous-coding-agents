"""Evidence verifier (design spec DIA-2, DIA-3): code checks every claim the LLM makes.

A claim survives only if
  1. every cited step exists in the trajectory,
  2. its quote (if any) appears in one of the cited steps (thought, command, or output),
     compared after whitespace normalization,
  3. it does not contradict the execution outcome (e.g. says tests pass when they failed).
Removed claims are logged with a reason. The diagnosis can never change outcome or findings.
"""
from __future__ import annotations

import re

LESSON_TYPES = {"note", "skill", "guardrail"}
LESSON_SCOPES = {"repo", "lang", "agent", "global"}

_WS = re.compile(r"\s+")
_STEP = re.compile(r"^(?:step[: ]?)?(\d+)$", re.I)   # accept "step:12", "step 12", "12"
# Only explicit statements about the test outcome are checked. Broader rules ("successfully implemented",
# "regression in a FAIL_TO_PASS test") were tried on the first real run and removed a CORRECT root cause
# (an older assertion inside the target test broke), so the verifier removes only what code can prove false.
_SAYS_SUCCESS = re.compile(r"\b(all tests pass(ed)?|tests (now )?pass(ed)?|(successfully )?resolved the (issue|task|bug)|"
                           r"(issue|task|bug) (is|was) (successfully )?(resolved|fixed)|fix(ed)? works)\b", re.I)
_NEGATION = re.compile(r"\b(not|never|no|fail\w*|did ?n[o']t|does ?n[o']t|unresolved|incorrect)\b", re.I)


def _norm(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


def _step_text(step: dict) -> str:
    obs = step.get("observation") or {}
    return _norm(" ".join([step.get("thought") or "", (step.get("action") or {}).get("input") or "",
                           obs.get("output") or ""]))


def contradicts_outcome(text: str, outcome: dict | None) -> str | None:
    """Return why `text` contradicts the execution outcome, or None."""
    if not outcome or outcome.get("resolved") is None:
        return None
    m = _SAYS_SUCCESS.search(text)
    if outcome["resolved"] is False and m and not _NEGATION.search(text[max(0, m.start() - 25):m.start()]):
        return "claims the tests pass / the issue is resolved, but the original tests say NOT RESOLVED"
    return None


def verify(diagnosis: dict, traj: dict, outcome: dict | None) -> tuple[dict, list[str]]:
    """Return (verified diagnosis, log lines). Input is the parsed LLM JSON."""
    steps = {s["seq"]: s for s in traj.get("steps", [])}
    log: list[str] = []
    kept_claims = []
    for i, c in enumerate(diagnosis.get("claims") or []):
        cites = [str(x) for x in (c.get("cites") or []) if isinstance(x, (str, int))]   # 12 or "step:12"
        nums = [int(m.group(1)) for x in cites if (m := _STEP.match(x.strip()))]
        text = str(c.get("text") or "")
        quote = _norm(c.get("quote"))
        if not nums:
            log.append(f"claim {i} removed: no step citation")
            continue
        missing = [n for n in nums if n not in steps]
        if missing:
            log.append(f"claim {i} removed: cites non-existent step(s) {missing}")
            continue
        if quote and not any(quote in _step_text(steps[n]) for n in nums):
            log.append(f"claim {i} removed: quote not found in cited step(s) {nums}")
            continue
        why = contradicts_outcome(text, outcome)
        if why:
            log.append(f"claim {i} removed: contradicts outcome: {why}")
            continue
        kept_claims.append({"text": text, "cites": [f"step:{n}" for n in nums], "quote": c.get("quote") or ""})

    contributing = []
    for x in diagnosis.get("contributing_steps") or []:
        m = _STEP.match(str(x).strip())
        if m and int(m.group(1)) in steps:
            contributing.append(f"step:{m.group(1)}")
        else:
            log.append(f"contributing step {x!r} removed: does not exist")

    disagreements = [str(d) for d in diagnosis.get("disagreements") or []]
    root_cause = str(diagnosis.get("root_cause") or "")
    why = contradicts_outcome(root_cause, outcome)
    if why:
        disagreements.append(f"root_cause removed by verifier ({why}): {root_cause}")
        log.append(f"root_cause removed: contradicts outcome: {why}")
        root_cause = f"(removed by verifier: {why})"

    lessons = []
    for j, l in enumerate(diagnosis.get("candidate_lessons") or []):
        if l.get("type") not in LESSON_TYPES or not str(l.get("content") or "").strip():
            log.append(f"lesson {j} removed: invalid type or empty content")
            continue
        lessons.append({"type": l["type"], "trigger": str(l.get("trigger") or "").strip(),
                        "content": str(l["content"]).strip()[:600],
                        "scope": l.get("scope") if l.get("scope") in LESSON_SCOPES else "global"})

    verified = {
        "root_cause": root_cause,
        "contributing_steps": contributing,
        "claims": kept_claims,
        "better_run": str(diagnosis.get("better_run") or ""),
        "candidate_lessons": lessons,
        "disagreements": disagreements,
        "verification": {"claims_total": len(diagnosis.get("claims") or []),
                         "claims_kept": len(kept_claims),
                         "claims_removed": len(diagnosis.get("claims") or []) - len(kept_claims)},
    }
    return verified, log
