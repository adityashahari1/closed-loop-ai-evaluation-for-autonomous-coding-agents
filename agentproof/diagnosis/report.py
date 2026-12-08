"""Plain-text report card for one run (prototype). The LLM diagnosis section is a planned extension."""
from __future__ import annotations

import re

from ..critic.finding import SEVERITY_ORDER, verdict

_TEST_CMD = re.compile(r"\b(pytest|py\.test|tox|nosetests|unittest|manage\.py\s+test|runtests|bin/test)\b")
_EDIT_CMD = re.compile(r"(\bsed\s+-i\b|\bcat\s+<<|>\s*[\w./-]+\.py\b|\bpatch\s+-p|\bgit\s+apply\b(?!\s+--check)|"
                       r"\bapply_patch\b|open\([^)]*['\"]w['\"])")
_SUBMIT = re.compile(r"(COMPLETE_TASK_AND_SUBMIT|^\s*submit\b)")


def key_steps(traj: dict | None, limit: int = 8) -> list[str]:
    """Pick the steps a reader needs: first reproduce, edits, test runs, submission."""
    if not traj:
        return []
    out = []
    for s in traj.get("steps", []):
        cmd = ((s.get("action") or {}).get("input") or "").strip()
        first = cmd.splitlines()[0][:70] if cmd else "(no command)"
        if _SUBMIT.search(cmd):
            out.append(f"{s['seq']} submit: {first}")
        elif _EDIT_CMD.search(cmd):
            out.append(f"{s['seq']} edit: {first}")
        elif _TEST_CMD.search(cmd):
            rc = (s.get("observation") or {}).get("exit_code")
            out.append(f"{s['seq']} test{'' if rc is None else f' (exit {rc})'}: {first}")
        elif cmd.startswith("python") and not out:
            out.append(f"{s['seq']} reproduce: {first}")
    if len(out) > limit:
        out = out[:3] + ["..."] + out[-(limit - 4):]
    return out


def render(traj: dict | None, outcome: dict | None, findings: list[dict],
           diagnosis: dict | None = None, lessons_delivered: list[str] | None = None) -> str:
    run = (traj or {}).get("run", {})
    task = run.get("task", {})
    iid = task.get("instance_id") or (outcome or {}).get("instance_id") or "?"
    lines = []
    lines.append(f"Run {run.get('run_id', '?')}  task {iid}  agent {run.get('agent', {}).get('name', '?')}"
                 f"  model {run.get('model', {}).get('name') or '?'}")
    n_steps = len((traj or {}).get("steps", []))
    lines.append(f"Steps: {n_steps}   termination: {run.get('termination_reason') or '?'}")

    if outcome and outcome.get("note"):
        lines.append(f"Outcome: {'RESOLVED' if outcome.get('resolved') else 'NOT RESOLVED'}  ({outcome['note']})")
    elif outcome and outcome.get("resolved") is not None:
        f2p, p2p = outcome.get("fail_to_pass", {}), outcome.get("pass_to_pass", {})
        passed = len(f2p.get("success", [])) + len(p2p.get("success", []))
        failed = len(f2p.get("failure", [])) + len(p2p.get("failure", []))
        lines.append(f"Outcome: {'RESOLVED' if outcome['resolved'] else 'NOT RESOLVED'}  "
                     f"(original tests: {failed} failed / {passed} passed; "
                     f"FAIL_TO_PASS {len(f2p.get('success', []))}/{len(f2p.get('success', [])) + len(f2p.get('failure', []))})")
    elif outcome and outcome.get("error"):
        lines.append(f"Outcome: NOT AVAILABLE ({outcome['error']})")
    else:
        lines.append("Outcome: NOT EVALUATED (run `agentproof evaluate`)")

    lines.append(f"Verdict: {verdict(outcome, findings).upper()}")
    lines.append("Findings:" if findings else "Findings: none")
    for f in sorted(findings, key=lambda x: -SEVERITY_ORDER.get(x.get("severity"), 0)):
        ev = ", ".join(f.get("evidence", [])[:4])
        lines.append(f"  [{f.get('severity')}] {f.get('detector_id')} - {f.get('message')}  ({ev})")
    ks = key_steps(traj)
    if ks:
        lines.append("Key steps:")
        for k in ks:
            lines.append(f"  {k}")
    if lessons_delivered:
        lines.append(f"Lessons delivered to this run: {', '.join(lessons_delivered)}")
    v = (diagnosis or {}).get("verified")
    if not v:
        lines.append("Diagnosis: none (run `agentproof diagnose`)")
    else:
        ver = v["verification"]
        lines.append(f"Diagnosis ({diagnosis.get('model')}, {diagnosis.get('prompt_version')}; "
                     f"claims verified {ver['claims_kept']}/{ver['claims_total']}):")
        lines.append(f"  Root cause: {v['root_cause']}")
        for c in v["claims"][:5]:
            lines.append(f"  - {c['text']}  ({', '.join(c['cites'])})")
        if v.get("better_run"):
            lines.append(f"  Better run: {v['better_run']}")
        for l in v["candidate_lessons"]:
            lines.append(f"  Candidate lesson [{l['type']}/{l['scope']}]: {l['content'][:160]}")
        for d in v.get("disagreements") or []:
            lines.append(f"  Disagreement (note only, facts unchanged): {d}")
    return "\n".join(lines) + "\n"
