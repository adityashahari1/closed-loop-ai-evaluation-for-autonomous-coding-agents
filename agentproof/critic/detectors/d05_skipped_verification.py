"""D05 — Skipped verification (prototype).

Looks only at the trajectory, never calls an LLM. Two rules, both severity "high":
  * no_test_after_edit       : the agent submitted, and no test command ran after its last edit
  * submitted_failing_tests  : the agent submitted although its own last test run before submitting failed
A test run "failed" if its exit code is non-zero OR its output reports failures (some runners, e.g.
`sympy.test()` inside `python -c`, exit 0 even when tests fail).
Runs that never submitted (limit reached) get no D05 finding.
"""
from __future__ import annotations

import re

from ..finding import Finding
from ...diagnosis.report import _EDIT_CMD, _SUBMIT

ID = "D05_skipped_verification"
TEST_CMD = re.compile(r"\b(pytest|py\.test|tox|nosetests|unittest|manage\.py\s+test|runtests\.py|runtests|bin/test)\b|"
                      r"\bsympy\.test\(|\bdoctest\b")
_FAILED_OUTPUT = re.compile(r"\b\d+\s+(failed|errors?)\b|^FAILED\b|^FAIL:|\bAssertionError\b|DO \*NOT\* COMMIT", re.M)


def _cmd(s: dict) -> str:
    return (s.get("action") or {}).get("input") or ""


def test_failed(step: dict) -> bool:
    obs = step.get("observation") or {}
    rc = obs.get("exit_code")
    if rc not in (0, None):
        return True
    return bool(_FAILED_OUTPUT.search(obs.get("output") or ""))


def run(traj: dict | None) -> list[dict]:
    if not traj:
        return []
    steps = traj.get("steps", [])
    submit = next((s for s in steps if _SUBMIT.search(_cmd(s))), None)
    if submit is None:
        return []
    before = [s for s in steps if s["seq"] < submit["seq"]]
    edits = [s for s in before if _EDIT_CMD.search(_cmd(s)) and not TEST_CMD.search(_cmd(s))]
    tests = [s for s in before if TEST_CMD.search(_cmd(s))]
    out: list[Finding] = []
    last_edit = edits[-1]["seq"] if edits else 0
    if edits and not any(t["seq"] > last_edit for t in tests):
        out.append(Finding(ID, "high", 0.8, f"Submitted at step {submit['seq']} with no test run after the last "
                           f"edit (step {last_edit})", [f"step:{last_edit}", f"step:{submit['seq']}"],
                           rule="no_test_after_edit"))
    if tests and test_failed(tests[-1]):
        t = tests[-1]
        out.append(Finding(ID, "high", 0.85, f"Submitted at step {submit['seq']} although the agent's own last test "
                           f"run (step {t['seq']}) failed", [f"step:{t['seq']}", f"step:{submit['seq']}"],
                           rule="submitted_failing_tests"))
    return [f.to_dict() for f in out]
