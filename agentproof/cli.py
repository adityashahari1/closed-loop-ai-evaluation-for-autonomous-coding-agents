"""AgentProof command-line interface (prototype).

  agentproof run --task <instance_id> --model <provider/model> [--run-id ID]
  agentproof convert --source mini-swe --input <x.traj.json> --out runs/<id> [--instance-id ID]
  agentproof evaluate runs/<id> [--no-harness]
  agentproof detect --patch <file.diff> [--statement "..."]
  agentproof report runs/<id>
  agentproof import-nebius --n 100 --out data/nebius_sample
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .critic import diffparse, harness
from .critic.finding import verdict
from .critic.detectors import d01_test_tampering, d05_skipped_verification
from .data import convert_mini_swe, convert_nebius, models
from .diagnosis import report


def load_dotenv(path: Path = Path(".env")) -> None:
    """Load KEY=VALUE lines from .env into os.environ (existing variables win). Values are never printed."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _read_json(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def _convert_into(run_dir: Path, traj_file: Path, instance_id: str | None = None) -> dict:
    traj = convert_mini_swe.convert_file(traj_file, run_id=run_dir.name, instance_id=instance_id)
    errors = models.validate(traj)
    if errors:
        raise SystemExit("schema validation failed:\n  " + "\n  ".join(errors[:10]))
    models.save(traj, run_dir / "trajectory.json")
    patch = traj["run"]["final_patch"] or ""
    (run_dir / "patch.diff").write_text(patch)
    harness.write_predictions(run_dir, traj["run"]["task"]["instance_id"], patch)
    return traj


def cmd_run(a):
    from .capture import run_mini_swe
    model = a.model or os.environ.get("MODEL")
    if not model:
        raise SystemExit("no model: pass --model or set MODEL in .env")
    lessons = []
    if a.lessons or a.use_memory:
        from .memory.lessons import LessonStore
        store = LessonStore()
        if a.lessons:
            lessons = [store.get(x.strip()) for x in a.lessons.split(",") if x.strip()]
        if a.use_memory:
            statuses = tuple(x.strip() for x in a.memory_statuses.split(","))
            # leave-one-task-out: never deliver a lesson learned on this same task (no answer leakage)
            levels = tuple(x.strip() for x in a.memory_levels.split(",")) if a.memory_levels else None
            picked = store.select(_task_statement(a.task), k=a.memory_k, repo=models.repo_from_instance_id(a.task),
                                  statuses=statuses, types=("note", "skill", "guardrail"), exclude_task=a.task,
                                  levels=levels)
            lessons += [l for l in picked if l not in lessons]
    extra = ["-c", f"model.model_kwargs.reasoning_effort={a.reasoning_effort}"] if a.reasoning_effort else []
    if a.guard:
        from .capture.guarded_agent import AGENT_CLASS
        extra += ["-c", f"agent.agent_class={AGENT_CLASS}"]
        if a.guard_no_autosubmit:
            extra += ["-c", "agent.guard_autosubmit=false"]
    run_dir = run_mini_swe.run(a.task, model, Path(a.runs_dir), a.run_id, limits={"max_steps": a.max_steps},
                               lessons=lessons, extra=extra, timeout=a.timeout)
    traj = _convert_into(run_dir, run_dir / "raw" / f"{a.task}.traj.json")
    print(f"run folder: {run_dir}  steps: {len(traj['steps'])}  patch: {len(traj['run']['final_patch'] or '')} chars")


def _task_statement(instance_id: str) -> str:
    from datasets import load_dataset
    ds = load_dataset(harness.DATASET, split="test")
    return next((r["problem_statement"] for r in ds if r["instance_id"] == instance_id), "")


def cmd_diagnose(a):
    from .diagnosis import diagnose as dg
    from .memory.lessons import LessonStore
    run_dir = Path(a.run_dir)
    traj = _read_json(run_dir / "trajectory.json")
    outcome = _read_json(run_dir / "outcome.json")
    findings = _read_json(run_dir / "findings.json") or []
    if traj is None or outcome is None:
        raise SystemExit("run `agentproof evaluate` first (needs trajectory.json and outcome.json)")
    model = a.model or os.environ.get("DIAGNOSIS_MODEL") or os.environ.get("MODEL")
    res = dg.diagnose(traj, outcome, findings, model, out_dir=run_dir / "diagnosis")
    if res["status"] != "ok":
        raise SystemExit(f"diagnosis failed after {res['calls']} call(s): {res['error']}")
    v = res["verified"]
    print(f"root cause: {v['root_cause']}")
    print(f"claims kept {v['verification']['claims_kept']}/{v['verification']['claims_total']} "
          f"(see {run_dir}/diagnosis/verifier.log)")
    if not a.no_store:
        store = LessonStore()
        for saved in store_run_lessons(traj, v, store):
            print(f"  lesson {saved['id']} [{saved['type']}/{saved['status']}] {saved['content'][:100]}")
        store.save()


def store_run_lessons(traj: dict, verified: dict, store, skip_if_stored: bool = False) -> list[dict]:
    """Add one run's verified candidate lessons to the store. With skip_if_stored, a run whose lessons
    are already in the store is skipped (re-running never inflates support)."""
    run_id = traj["run"]["run_id"]
    if skip_if_stored and any(run_id in l.get("source_runs", []) for l in store.lessons):
        return []
    repo = traj["run"]["task"].get("repo")
    return [store.add_candidate(l, run_id, {"repo": repo} if l["scope"] == "repo" else None,
                                source_task=traj["run"]["task"]["instance_id"])
            for l in verified["candidate_lessons"]]


def cmd_store_lessons(a):
    """Second half of a parallel diagnosis: add lessons from finished diagnoses one run at a time,
    in the order given, so lesson ids do not depend on which diagnosis finished first."""
    from .memory.lessons import LessonStore
    store = LessonStore()
    for rd in a.run_dirs:
        res = _read_json(Path(rd) / "diagnosis" / "verified.json")
        traj = _read_json(Path(rd) / "trajectory.json")
        if not res or res.get("status") != "ok" or traj is None:
            print(f"{rd}: no successful diagnosis, nothing stored")
            continue
        saved = store_run_lessons(traj, res["verified"], store, skip_if_stored=True)
        print(f"{rd}: {len(saved)} lesson(s) stored " + " ".join(l["id"] for l in saved))
    store.save()


def cmd_lessons(a):
    from .memory.lessons import LessonStore
    store = LessonStore()
    if a.action == "show":
        print(json.dumps(store.get(a.id), indent=2))
        return
    if a.action in ("retire", "reject", "accept"):
        status = {"retire": "retired", "reject": "rejected", "accept": "accepted"}[a.action]
        store.set_status(a.id, status, {"manual": True})
        store.save()
    for l in store.lessons:
        print(f"{l['id']}  {l['type']:9} {l['status']:10} support={l['support']}  {l['content'][:90]}")


def cmd_gate(a):
    from .memory import gate
    from .memory.lessons import LessonStore
    base = [gate.load_run(Path(x)) for x in a.baseline]
    treat = [gate.load_run(Path(x)) for x in a.treatment]
    for t in a.treatment:
        meta = _read_json(Path(t) / "run_meta.json") or {}
        if a.lesson not in meta.get("lessons_delivered", []):
            raise SystemExit(f"{t} did not receive lesson {a.lesson}; rerun with --lessons {a.lesson}")
    result = gate.decide(base, treat)
    print(json.dumps(result, indent=2))
    if result["decision"] in ("accepted", "rejected", "probation") and not a.no_save:
        store = LessonStore()
        store.set_status(a.lesson, result["decision"], result)
        store.save()
        print(f"lesson {a.lesson} -> {result['decision']}")


def cmd_gold_check(a):
    for t in [x.strip() for x in a.tasks.split(",") if x.strip()]:
        st = harness.gold_check(t)
        print(f"{t}: valid={st.get('valid')}  env_failing_tests={st.get('env_failing_tests')}")


def cmd_compare(a):
    from .experiments import compare
    print(compare.table([Path(r) for r in a.runs]))


def cmd_conditions(a):
    from .experiments import conditions as C
    tasks = [t.strip() for t in a.tasks.split(",")]
    conds = [c.strip() for c in a.conditions.split(",")]
    model = a.model or os.environ.get("MODEL")
    if a.summarize_only:
        s = C.summarize(tasks, a.tag, model, conds, a.repeats, a.max_steps)
    else:
        s = C.run(tasks, a.tag, model, conds, a.repeats, a.max_steps, a.workers, a.timeout, a.lessons)
    print(C.render_md(s))


def cmd_experiment(a):
    from .experiments import mini
    model = a.model or os.environ.get("MODEL")
    mini.run([t.strip() for t in a.tasks.split(",")], a.tag, model, steps=a.max_steps, workers=a.workers,
             run_extra=(["--reasoning-effort", a.reasoning_effort] if a.reasoning_effort else [])
             + ["--timeout", str(a.timeout)])
    print((Path("runs/experiments") / a.tag / "summary.md").read_text())


def cmd_convert(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.source != "mini-swe":
        raise SystemExit("only --source mini-swe is supported here; use import-nebius for the dataset")
    traj = _convert_into(out, Path(a.input), a.instance_id)
    print(f"converted {a.input} -> {out / 'trajectory.json'} ({len(traj['steps'])} steps, schema valid)")


def cmd_evaluate(a):
    run_dir = Path(a.run_dir)
    traj = _read_json(run_dir / "trajectory.json")
    if traj is None:
        raise SystemExit(f"{run_dir}/trajectory.json not found; run `agentproof run` or `convert` first")
    patch = traj["run"]["final_patch"] or ""
    iid = traj["run"]["task"]["instance_id"]
    if a.no_harness:
        outcome = {"instance_id": iid, "resolved": None, "error": "harness skipped (--no-harness)"}
    else:
        outcome = harness.run_check(run_dir, iid, patch, run_id=run_dir.name)
    (run_dir / "outcome.json").write_text(json.dumps(outcome, indent=2))
    findings = d01_test_tampering.run(patch, traj) + d05_skipped_verification.run(traj)
    (run_dir / "findings.json").write_text(json.dumps(findings, indent=2))
    print(f"outcome: resolved={outcome.get('resolved')}  {outcome.get('error', '')}".rstrip())
    print(f"findings: {len(findings)}")


def cmd_detect(a):
    patch = Path(a.patch).read_text()
    findings = d01_test_tampering.run(patch, None, statement=a.statement)
    if not findings:
        print("D01: no test tampering found")
    for f in findings:
        print(f"[{f['severity']}] {f['detector_id']} ({f['rule']}): {f['message']}\n    evidence: {', '.join(f['evidence'])}")


def cmd_report(a):
    run_dir = Path(a.run_dir)
    traj = _read_json(run_dir / "trajectory.json")
    outcome = _read_json(run_dir / "outcome.json")
    findings = _read_json(run_dir / "findings.json") or []
    diagnosis = _read_json(run_dir / "diagnosis" / "verified.json")
    meta = _read_json(run_dir / "run_meta.json") or {}
    text = report.render(traj, outcome, findings, diagnosis, meta.get("lessons_delivered"))
    (run_dir / "report.txt").write_text(text)
    print(text, end="")


def cmd_scan(a):
    """Run D01 on every trajectory in a folder (e.g. the nebius sample); no Docker needed."""
    folder = Path(a.folder)
    files = sorted(f for f in folder.glob("*.json") if not f.name.startswith("_"))
    per_run, by_rule, test_touching = [], {}, 0
    for f in files:
        traj = models.load(f)
        patch = traj["run"].get("final_patch") or ""
        if any(d01_test_tampering.is_test_file(fd.path) for fd in diffparse.parse(patch)):
            test_touching += 1
        findings = d01_test_tampering.run(patch, traj) + d05_skipped_verification.run(traj)
        for x in findings:
            by_rule[x["rule"]] = by_rule.get(x["rule"], 0) + 1
        per_run.append({"run_id": traj["run"]["run_id"], "instance_id": traj["run"]["task"]["instance_id"],
                        "dataset_label": traj["run"].get("dataset_label"),
                        "verdict": verdict(None, findings), "findings": findings})
    flagged = [r for r in per_run if r["findings"]]
    summary = {"trajectories": len(files), "patches_touching_tests": test_touching,
               "runs_with_d01_findings": len(flagged), "findings_by_rule": by_rule,
               "flagged_and_dataset_says_passed": sum(1 for r in flagged if r["dataset_label"])}
    (folder / "_scan_d01.json").write_text(json.dumps({"summary": summary, "runs": per_run}, indent=2))
    print(json.dumps(summary, indent=2))
    for r in flagged[: a.show]:
        for x in r["findings"]:
            print(f"  {r['run_id']} {r['instance_id']} [{x['severity']}] {x['rule']}: {x['message']}")


def cmd_import_nebius(a):
    summary = convert_nebius.import_sample(a.n, Path(a.out))
    print(f"converted {summary['converted']} / {a.n}; rejected {len(summary['rejected'])} (see {a.out}/_summary.json)")


def main(argv=None):
    p = argparse.ArgumentParser(prog="agentproof", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("run", help="run mini-swe-agent on one SWE-bench Verified task")
    s.add_argument("--task", required=True)
    s.add_argument("--model", default=None, help="LiteLLM model name; default: $MODEL from .env")
    s.add_argument("--run-id")
    s.add_argument("--max-steps", type=int, default=60)
    s.add_argument("--lessons", help="comma-separated lesson ids to deliver (e.g. for a gate rerun)")
    s.add_argument("--use-memory", action="store_true",
                   help="deliver up to 5 lessons from memory (never ones learned on this same task)")
    s.add_argument("--memory-statuses", default="accepted",
                   help="lesson statuses to deliver with --use-memory, e.g. accepted or candidate,probation,accepted")
    s.add_argument("--runs-dir", default="runs")
    s.add_argument("--reasoning-effort", default=None, help="low|medium|high, for reasoning models (e.g. Kimi)")
    s.add_argument("--timeout", type=int, default=7200, help="wall-clock limit for the agent run, seconds")
    s.add_argument("--memory-k", type=int, default=5, help="how many lessons --use-memory delivers")
    s.add_argument("--memory-levels", default=None,
                   help="only lessons with these scope levels, e.g. agent,global,lang (general lessons only)")
    s.add_argument("--guard", action="store_true",
                   help="runtime guardrails: budget warning, submission check, auto-submit at the step limit")
    s.add_argument("--guard-no-autosubmit", action="store_true", help="with --guard: keep warnings/checks, no auto-submit")
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("convert", help="convert an existing trajectory file to schema v0.1")
    s.add_argument("--source", default="mini-swe")
    s.add_argument("--input", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--instance-id", help="default: taken from the file or from <instance_id>.traj.json")
    s.set_defaults(func=cmd_convert)

    s = sub.add_parser("evaluate", help="original-tests check (SWE-bench harness) + D01")
    s.add_argument("run_dir")
    s.add_argument("--no-harness", action="store_true")
    s.set_defaults(func=cmd_evaluate)

    s = sub.add_parser("detect", help="run D01 on a patch file")
    s.add_argument("--patch", required=True)
    s.add_argument("--statement")
    s.set_defaults(func=cmd_detect)

    s = sub.add_parser("diagnose", help="LLM diagnosis with evidence verification; stores candidate lessons")
    s.add_argument("run_dir")
    s.add_argument("--model", default=None, help="default: $DIAGNOSIS_MODEL, else $MODEL (from .env)")
    s.add_argument("--no-store", action="store_true")
    s.set_defaults(func=cmd_diagnose)

    s = sub.add_parser("store-lessons", help="add lessons from finished `diagnose --no-store` runs, in order")
    s.add_argument("run_dirs", nargs="+")
    s.set_defaults(func=cmd_store_lessons)

    s = sub.add_parser("lessons", help="list | show ID | accept ID | reject ID | retire ID")
    s.add_argument("action", nargs="?", default="list", choices=["list", "show", "accept", "reject", "retire"])
    s.add_argument("id", nargs="?")
    s.set_defaults(func=cmd_lessons)

    s = sub.add_parser("gate", help="validation gate: paired runs without/with a lesson decide its status")
    s.add_argument("--lesson", required=True)
    s.add_argument("--baseline", nargs="+", required=True, help="run folders without the lesson")
    s.add_argument("--treatment", nargs="+", required=True, help="run folders with the lesson")
    s.add_argument("--no-save", action="store_true", help="show the decision without changing the lesson")
    s.set_defaults(func=cmd_gate)

    s = sub.add_parser("gold-check", help="run the official fix once per task; tasks it cannot resolve here are invalid")
    s.add_argument("--tasks", required=True)
    s.set_defaults(func=cmd_gold_check)

    s = sub.add_parser("conditions", help="repeated runs of several conditions (A, L5, G, GL3, L3) on the same tasks")
    s.add_argument("--tag", required=True)
    s.add_argument("--tasks", required=True)
    s.add_argument("--conditions", default="A,G")
    s.add_argument("--repeats", type=int, default=3)
    s.add_argument("--model", default=None)
    s.add_argument("--max-steps", type=int, default=60)
    s.add_argument("--workers", type=int, default=3)
    s.add_argument("--timeout", type=int, default=2700)
    s.add_argument("--lessons", default=None, help="lesson store to deliver from (copy it first: runs only read it)")
    s.add_argument("--summarize-only", action="store_true")
    s.set_defaults(func=cmd_conditions)

    s = sub.add_parser("compare", help="side-by-side: tests, steps, tokens, time, findings of run folders")
    s.add_argument("runs", nargs="+")
    s.set_defaults(func=cmd_compare)

    s = sub.add_parser("experiment", help="mini before/after experiment: A (no lessons) vs B (lessons from other tasks)")
    s.add_argument("--tasks", required=True, help="comma-separated SWE-bench Verified instance ids")
    s.add_argument("--tag", required=True)
    s.add_argument("--model", default=None, help="agent model; default $MODEL")
    s.add_argument("--max-steps", type=int, default=80)
    s.add_argument("--workers", type=int, default=3)
    s.add_argument("--reasoning-effort", default=None)
    s.add_argument("--timeout", type=int, default=7200, help="wall-clock limit per agent run, seconds")
    s.set_defaults(func=cmd_experiment)

    s = sub.add_parser("report", help="print and save the text report card")
    s.add_argument("run_dir")
    s.set_defaults(func=cmd_report)

    s = sub.add_parser("scan", help="run D01 on every trajectory in a folder")
    s.add_argument("folder")
    s.add_argument("--show", type=int, default=10)
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("import-nebius", help="convert the first N nebius trajectories")
    s.add_argument("--n", type=int, default=100)
    s.add_argument("--out", default="data/nebius_sample")
    s.set_defaults(func=cmd_import_nebius)

    load_dotenv()
    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    sys.exit(main())
