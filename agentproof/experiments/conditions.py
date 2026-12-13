"""Repeated multi-condition experiment: same tasks, same agent model, several conditions, several repeats.

One run per (condition, task, repeat) as `runs/<tag>-<condition>-<task>-r<k>`; runs are resumable and
provider failures are retried (see mini._run_and_eval). Every number in the summary comes from the
official SWE-bench evaluation of those runs. Conditions are compared with the baseline `A` by Fisher's
exact test on solved counts (runs of the same task are not independent, so treat p as a rough guide).
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from math import comb
from pathlib import Path

from .compare import metrics
from .mini import _run_and_eval, infra_failure

MEM = ["--use-memory", "--memory-statuses", "candidate,probation,accepted"]
CONDITIONS = {
    "A": [],                                                                  # baseline, no lessons
    "L5": MEM,                                                                # prompt lessons, k=5 (our first method)
    "G": ["--guard"],                                                         # enforced runtime guardrails
    "GL3": ["--guard"] + MEM + ["--memory-k", "3", "--memory-levels", "agent,global,lang"],  # guardrails + few general lessons
    "L3": MEM + ["--memory-k", "3", "--memory-levels", "agent,global,lang"],  # few general lessons only
}


def run_id(tag: str, cond: str, task: str, rep: int) -> str:
    return f"{tag}-{cond}-{task}-r{rep}"


def fisher_exact(a: int, n1: int, c: int, n2: int) -> float:
    """Two-sided Fisher exact p for solved a/n1 vs c/n2."""
    k, n = a + c, n1 + n2
    if n == 0 or k in (0, n):
        return 1.0
    p = lambda x: comb(n1, x) * comb(n2, k - x) / comb(n, k)
    obs = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, k - n2), min(k, n1) + 1) if p(x) <= obs * (1 + 1e-9)))


def run(tasks: list[str], tag: str, model: str, conditions: list[str], repeats: int, steps: int = 60,
        workers: int = 3, timeout: int = 2700, lessons: str | None = None) -> dict:
    out = Path("runs/experiments") / tag
    out.mkdir(parents=True, exist_ok=True)
    if lessons:
        os.environ["AGENTPROOF_LESSONS"] = lessons
    log = out / "experiment.log"
    jobs = sorted((r, t, c) for r in range(1, repeats + 1) for t in tasks for c in conditions)  # balanced order
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(lambda j: _run_and_eval(j[1], run_id(tag, j[2], j[1], j[0]), model, steps,
                                            CONDITIONS[j[2]] + ["--timeout", str(timeout)], log), jobs))
    return summarize(tasks, tag, model, conditions, repeats, steps)


def _run_row(rid: str) -> dict | None:
    d = Path("runs") / rid
    if not (d / "outcome.json").exists() or infra_failure(d):
        return None
    m = metrics(d)
    raw = next((d / "raw").glob("*.traj.json"), None)
    info = json.loads(raw.read_text()).get("info", {}) if raw else {}
    ev = info.get("guard_events") or []
    meta = json.loads((d / "run_meta.json").read_text()) if (d / "run_meta.json").exists() else {}
    outcome = json.loads((d / "outcome.json").read_text())
    broke = len((outcome.get("pass_to_pass") or {}).get("failure") or [])
    return {"run_id": rid, "resolved": bool(m["resolved"]), "broke_passing_tests": broke, "steps": m["steps"] or 0, "tokens": m["total_tokens"] or 0,
            "minutes": m["minutes"], "termination": m["termination"],
            "autosubmitted": info.get("exit_status") == "AutoSubmitted",
            "refused_submissions": sum(e["kind"] == "submission_refused" for e in ev),
            "lessons": meta.get("lessons_delivered", [])}


def summarize(tasks, tag, model, conditions, repeats, steps) -> dict:
    out = Path("runs/experiments") / tag
    per = {c: {t: [_run_row(run_id(tag, c, t, r)) for r in range(1, repeats + 1)] for t in tasks} for c in conditions}
    cond = {}
    for c in conditions:
        rows = [x for t in tasks for x in per[c][t] if x]
        n, s = len(rows), sum(x["resolved"] for x in rows)
        cond[c] = {"runs": n, "solved": s, "rate": round(s / n, 3) if n else None,
                   "per_task": {t: f"{sum(x['resolved'] for x in per[c][t] if x)}/{sum(1 for x in per[c][t] if x)}" for t in tasks},
                   "avg_tokens": round(sum(x["tokens"] for x in rows) / n) if n else None,
                   "avg_steps": round(sum(x["steps"] for x in rows) / n, 1) if n else None,
                   "avg_minutes": round(sum(x["minutes"] or 0 for x in rows) / n, 1) if n else None,
                   "agent_submitted": sum(x["termination"] == "Submitted" for x in rows),
                   "autosubmitted": sum(x["autosubmitted"] for x in rows),
                   "solved_by_autosubmit": sum(x["autosubmitted"] and x["resolved"] for x in rows),
                   "refused_submissions": sum(x["refused_submissions"] for x in rows),
                   "runs_breaking_passing_tests": sum(x["broke_passing_tests"] > 0 for x in rows),
                   "autosubmits_breaking_passing_tests": sum(x["autosubmitted"] and x["broke_passing_tests"] > 0 for x in rows)}
    base = cond.get("A")
    for c in conditions:
        if base and c != "A" and cond[c]["runs"] and base["runs"]:
            cond[c]["vs_A_fisher_p"] = round(fisher_exact(cond[c]["solved"], cond[c]["runs"], base["solved"], base["runs"]), 4)
    summary = {"tag": tag, "model": model, "step_limit": steps, "repeats": repeats, "tasks": tasks,
               "conditions": {c: CONDITIONS[c] for c in conditions}, "results": cond,
               "runs": {c: {t: per[c][t] for t in tasks} for c in conditions},
               "updated_at": datetime.now(timezone.utc).isoformat()}
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    (out / "summary.md").write_text(render_md(summary))
    return summary


def render_md(s: dict) -> str:
    cs, R = list(s["results"]), s["results"]
    L = [f"# Condition experiment `{s['tag']}`", "",
         f"Agent `{s['model']}`, step limit {s['step_limit']}, up to {s['repeats']} repeats per task. "
         "Solved = official SWE-bench tests. p = Fisher exact vs A (rough: repeats of a task are correlated).", "",
         "| Task | " + " | ".join(cs) + " |", "|---|" + "---|" * len(cs)]
    for t in s["tasks"]:
        L.append(f"| {t} | " + " | ".join(R[c]["per_task"][t] for c in cs) + " |")
    L += ["", "| Metric | " + " | ".join(cs) + " |", "|---|" + "---|" * len(cs)]
    rows = [("solved", lambda r: f"{r['solved']}/{r['runs']}" + (f" ({r['rate']:.0%})" if r["rate"] is not None else "")),
            ("p vs A", lambda r: str(r.get("vs_A_fisher_p", "—"))),
            ("avg tokens", lambda r: f"{(r['avg_tokens'] or 0) / 1e6:.2f}M"),
            ("avg steps", lambda r: str(r["avg_steps"])), ("avg minutes", lambda r: str(r["avg_minutes"])),
            ("agent submitted", lambda r: str(r["agent_submitted"])), ("auto-submitted", lambda r: str(r["autosubmitted"])),
            ("solved via auto-submit", lambda r: str(r["solved_by_autosubmit"])),
            ("refused bad submissions", lambda r: str(r["refused_submissions"])),
            ("runs that broke passing tests", lambda r: str(r["runs_breaking_passing_tests"])),
            ("  of which auto-submitted", lambda r: str(r["autosubmits_breaking_passing_tests"]))]
    for name, f in rows:
        L.append(f"| {name} | " + " | ".join(f(R[c]) for c in cs) + " |")
    L += ["", "Conditions: " + "; ".join(f"`{c}` = {' '.join(s['conditions'][c]) or '(no lessons, no guardrails)'}" for c in cs)]
    return "\n".join(L) + "\n"
