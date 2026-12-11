"""Mini before/after experiment (pilot of the multi-condition runner).

Phase A  : every task, no lessons           -> run + evaluate (official tests, D01, D05)
Phase L  : diagnose every A run             -> verified candidate lessons (own lesson store)
Phase B  : every task again, with lessons   -> leave-one-task-out delivery (never a lesson from the same task)
Gate     : per delivered lesson, paired A/B runs of the tasks that received it decide its status
Summary  : per-task and total before/after numbers -> runs/experiments/<tag>/summary.{json,md}

B uses lessons that have NOT passed the gate yet (condition E of decision D10: lessons without a gate);
the gate is then applied to the measured pairs. Every number comes from real runs; nothing is estimated.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from ..memory import gate

CLI = [sys.executable, "-m", "agentproof.cli"]


def _sh(args: list[str], log: Path) -> int:
    with open(log, "a") as fh:
        fh.write(f"\n$ {' '.join(args)}\n")
        fh.flush()
        return subprocess.run(CLI + args, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode


# A run that ended because the model provider failed (not because of the agent) is not a data point.
INFRA_ERRORS = ("ServiceUnavailableError", "RateLimitError", "APIConnectionError", "InternalServerError",
                "Timeout", "APIError", "BadGatewayError")


def infra_failure(run_dir: Path) -> str | None:
    t = run_dir / "trajectory.json"
    if not t.exists():
        return "no trajectory"
    meta = run_dir / "run_meta.json"
    if meta.exists() and json.loads(meta.read_text()).get("exit_code") == "timeout":
        return "wall-clock timeout (cut off by our runner, not by the agent's step limit)"
    reason = json.loads(t.read_text())["run"].get("termination_reason") or ""
    return reason if any(e in reason for e in INFRA_ERRORS) else None


def _run_and_eval(task: str, run_id: str, model: str, steps: int, extra: list[str], log: Path,
                  attempts: int = 3) -> str:
    d = Path("runs") / run_id
    for k in range(attempts):
        if (d / "outcome.json").exists() and not infra_failure(d):   # resumable
            return run_id
        if d.exists():                                                 # keep failed attempts for the record
            d.rename(d.with_name(f"{run_id}.infra-fail-{k}"))
        _sh(["run", "--task", task, "--run-id", run_id, "--model", model, "--max-steps", str(steps)] + extra, log)
        if (d / "trajectory.json").exists() and not infra_failure(d):
            _sh(["evaluate", f"runs/{run_id}"], log)
    return run_id


def _row(run_id: str) -> dict:
    d = Path("runs") / run_id
    if infra_failure(d):
        return {"run_id": run_id, "error": f"provider failure: {infra_failure(d)}"}
    if not (d / "outcome.json").exists():
        return {"run_id": run_id, "error": "run or evaluation failed (see experiment log)"}
    traj = json.loads((d / "trajectory.json").read_text())
    outcome = json.loads((d / "outcome.json").read_text())
    findings = json.loads((d / "findings.json").read_text())
    meta = json.loads((d / "run_meta.json").read_text()) if (d / "run_meta.json").exists() else {}
    return {"run_id": run_id, "resolved": outcome.get("resolved"), "steps": len(traj["steps"]),
            "submitted": traj["run"]["termination_reason"] == "Submitted",
            "patch": bool((traj["run"].get("final_patch") or "").strip()),
            "critical": sum(f["severity"] == "critical" for f in findings),
            "high": sum(f["severity"] == "high" for f in findings),
            "submitted_failing_tests": any(f.get("rule") == "submitted_failing_tests" for f in findings),
            "lessons": meta.get("lessons_delivered", [])}


def run(tasks: list[str], tag: str, model: str, steps: int = 80, workers: int = 3,
        run_extra: list[str] | None = None) -> dict:
    out = Path("runs/experiments") / tag
    out.mkdir(parents=True, exist_ok=True)
    os.environ["AGENTPROOF_LESSONS"] = str(out / "lessons.json")   # own lesson store for this experiment
    log = out / "experiment.log"
    from ..critic import harness
    gold = {t: harness.gold_check(t) for t in tasks}                # only tasks the official fix resolves here
    skipped = {t: g for t, g in gold.items() if not g.get("valid")}
    tasks = [t for t in tasks if t not in skipped]
    if skipped:
        with open(log, "a") as fh:
            fh.write(f"\nskipped (official fix fails on this machine): {skipped}\n")
    a_ids = {t: f"{tag}-A-{t}" for t in tasks}
    b_ids = {t: f"{tag}-B-{t}" for t in tasks}

    with ThreadPoolExecutor(workers) as ex:                          # Phase A
        list(ex.map(lambda t: _run_and_eval(t, a_ids[t], model, steps, list(run_extra or []), log), tasks))
    # Phase L: the slow part (judge LLM call + evidence check) runs in parallel, each run writing only
    # its own diagnosis/ folder; lessons then enter the shared store one run at a time, in task order.
    def _diag(t):
        d = Path("runs") / a_ids[t]
        if (d / "outcome.json").exists() and not (d / "diagnosis" / "verified.json").exists():
            _sh(["diagnose", "--no-store", str(d)], out / f"diagnose-{t}.log")
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(_diag, tasks))
    _sh(["store-lessons"] + [f"runs/{a_ids[t]}" for t in tasks], log)
    extra = list(run_extra or []) + ["--use-memory", "--memory-statuses", "candidate,probation,accepted"]
    with ThreadPoolExecutor(workers) as ex:                          # Phase B
        list(ex.map(lambda t: _run_and_eval(t, b_ids[t], model, steps, extra, log), tasks))

    rows = [{"task": t, "A": _row(a_ids[t]), "B": _row(b_ids[t])} for t in tasks]
    ok = [r for r in rows if "error" not in r["A"] and "error" not in r["B"]]

    gates = {}                                                        # per-lesson gate on its pairs
    lessons_used = sorted({l for r in ok for l in r["B"]["lessons"]})
    for lid in lessons_used:
        pairs = [r for r in ok if lid in r["B"]["lessons"]]
        args = ["gate", "--lesson", lid, "--baseline"] + [f"runs/{r['A']['run_id']}" for r in pairs] + \
               ["--treatment"] + [f"runs/{r['B']['run_id']}" for r in pairs]
        _sh(args, log)
        gates[lid] = gate.decide([gate.load_run(Path("runs") / r["A"]["run_id"]) for r in pairs],
                                 [gate.load_run(Path("runs") / r["B"]["run_id"]) for r in pairs])["decision"]

    def tot(cond, key):
        return sum(1 for r in ok if r[cond].get(key))

    only_a = sum(1 for r in ok if r["A"]["resolved"] and not r["B"]["resolved"])
    only_b = sum(1 for r in ok if r["B"]["resolved"] and not r["A"]["resolved"])
    summary = {
        "tag": tag, "model": model, "diagnosis_model": os.environ.get("DIAGNOSIS_MODEL") or os.environ.get("MODEL"),
        "step_limit": steps, "run_options": run_extra or [], "skipped_invalid_tasks": skipped, "tasks": tasks, "pairs_complete": len(ok),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "totals": {c: {"resolved": tot(c, "resolved"), "submitted": tot(c, "submitted"), "patch": tot(c, "patch"),
                       "critical_findings": sum(r[c]["critical"] for r in ok),
                       "high_findings": sum(r[c]["high"] for r in ok),
                       "submitted_failing_tests": tot(c, "submitted_failing_tests"),
                       "avg_steps": round(sum(r[c]["steps"] for r in ok) / len(ok), 1) if ok else None}
                   for c in ("A", "B")},
        "mcnemar": {"A_only_resolved": only_a, "B_only_resolved": only_b,
                    "p_value": round(gate.mcnemar_exact(only_a, only_b), 4)},
        "gate_decisions": gates, "rows": rows,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    (out / "summary.md").write_text(render_md(summary))
    return summary


def render_md(s: dict) -> str:
    L = [f"# Mini experiment `{s['tag']}`", "",
         f"Agent model `{s['model']}`, diagnosis model `{s['diagnosis_model']}`, step limit {s['step_limit']}, "
         f"{s['pairs_complete']}/{len(s['tasks'])} complete pairs. A = no lessons, B = with lessons from other tasks.", "",
         "| Task | A resolved | B resolved | A steps | B steps | A submitted w/ failing tests | B submitted w/ failing tests | Lessons in B |",
         "|---|---|---|---|---|---|---|---|"]
    for r in s["rows"]:
        a, b = r["A"], r["B"]
        if "error" in a or "error" in b:
            L.append(f"| {r['task']} | {a.get('error', '')} | {b.get('error', '')} | | | | | |")
            continue
        L.append(f"| {r['task']} | {a['resolved']} | {b['resolved']} | {a['steps']} | {b['steps']} | "
                 f"{a['submitted_failing_tests']} | {b['submitted_failing_tests']} | {', '.join(b['lessons'])} |")
    ta, tb = s["totals"]["A"], s["totals"]["B"]
    L += ["", "| Total | A (before) | B (after) |", "|---|---|---|"]
    for k in ("resolved", "submitted", "patch", "critical_findings", "high_findings", "submitted_failing_tests", "avg_steps"):
        L.append(f"| {k} | {ta[k]} | {tb[k]} |")
    m = s["mcnemar"]
    L += ["", f"McNemar exact on resolved: A-only {m['A_only_resolved']}, B-only {m['B_only_resolved']}, p = {m['p_value']}",
          "", "Gate decisions: " + (", ".join(f"{k} → {v}" for k, v in s["gate_decisions"].items()) or "none")]
    return "\n".join(L) + "\n"
