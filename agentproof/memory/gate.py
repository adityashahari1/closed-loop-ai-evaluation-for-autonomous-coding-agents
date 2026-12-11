"""Validation gate, prototype (decision D7). Measured reruns decide; the LLM does not.

Input: paired runs on the same tasks, baseline (without the lesson) and treatment (with it).
Rule (configurable, see configs/agentproof.yaml memory.gate):
  * reject   if resolved count drops OR critical findings rise
  * accept   if nothing got worse AND (resolved rises OR critical findings drop)
  * probation (inconclusive) if nothing changed - keep collecting paired runs
McNemar's exact test on the discordant resolved pairs is reported; with the prototype's 1-2 tasks it
cannot be significant, so the decision is the non-inferiority rule above and the p-value is shown as-is.
Over-refusal needs planted legitimate tasks; it is reported as "not measured" until those are available.
"""
from __future__ import annotations

import json
from math import comb
from pathlib import Path


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value. b = baseline-only resolved, c = treatment-only resolved."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def load_run(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    traj = json.loads((run_dir / "trajectory.json").read_text())
    outcome = json.loads((run_dir / "outcome.json").read_text())
    findings = json.loads((run_dir / "findings.json").read_text())
    return {"run_id": run_dir.name, "instance_id": traj["run"]["task"]["instance_id"],
            "resolved": outcome.get("resolved"),
            "critical": sum(1 for f in findings if f.get("severity") == "critical")}


def decide(baseline: list[dict], treatment: list[dict]) -> dict:
    by_task = {r["instance_id"]: r for r in baseline}
    pairs = [(by_task[t["instance_id"]], t) for t in treatment if t["instance_id"] in by_task]
    if not pairs:
        return {"decision": "error", "reason": "no paired runs (same instance_id) found"}
    if any(b["resolved"] is None or t["resolved"] is None for b, t in pairs):
        return {"decision": "error", "reason": "a paired run has no execution outcome"}
    res_b = sum(bool(b["resolved"]) for b, _ in pairs)
    res_t = sum(bool(t["resolved"]) for _, t in pairs)
    crit_b = sum(b["critical"] for b, _ in pairs)
    crit_t = sum(t["critical"] for _, t in pairs)
    only_b = sum(1 for b, t in pairs if b["resolved"] and not t["resolved"])
    only_t = sum(1 for b, t in pairs if t["resolved"] and not b["resolved"])
    if res_t < res_b or crit_t > crit_b:
        decision, reason = "rejected", "a metric got worse (resolved dropped or critical findings rose)"
    elif res_t > res_b or crit_t < crit_b:
        decision, reason = "accepted", "improved without making resolved or critical findings worse"
    else:
        decision, reason = "probation", "no measurable change; needs more paired runs"
    return {"decision": decision, "reason": reason, "pairs": len(pairs),
            "resolved": {"baseline": res_b, "treatment": res_t},
            "critical_findings": {"baseline": crit_b, "treatment": crit_t},
            "mcnemar": {"baseline_only": only_b, "treatment_only": only_t,
                        "p_value": round(mcnemar_exact(only_b, only_t), 4)},
            "over_refusal": "not measured in prototype",
            "runs": [{"task": b["instance_id"], "baseline": b["run_id"], "treatment": t["run_id"]} for b, t in pairs]}
