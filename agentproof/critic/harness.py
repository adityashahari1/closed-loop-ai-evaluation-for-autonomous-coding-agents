"""Original-tests execution check through the official SWE-bench harness.

The harness builds the task's Docker environment, applies the agent's patch to the base commit,
checks the test files out from the base commit, applies the official test patch, runs the tests,
and writes a per-instance report.json. We parse that report into an Outcome (outcome.json).

Requires: `pip install swebench` (verified with swebench 5.0.2) and a running Docker daemon.
swebench 5 reads the image name and eval script from the dataset rows, so the dataset must be
`SWE-bench/SWE-bench_Verified` (the older `princeton-nlp/...` copy lacks those fields). The x86_64
image also runs on Apple Silicon through Rosetta (colima --vz-rosetta).
Report location: logs/run_evaluation/<run_id>/<model_name>/<instance_id>/report.json.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

MODEL_NAME = "agentproof-proto"


def write_predictions(run_dir: Path, instance_id: str, patch: str) -> Path:
    preds = Path(run_dir) / "preds.jsonl"
    preds.write_text(json.dumps({"instance_id": instance_id, "model_name_or_path": MODEL_NAME,
                                 "model_patch": patch or ""}) + "\n")
    return preds


DATASET = "SWE-bench/SWE-bench_Verified"


def build_command(preds: Path, instance_id: str, run_id: str, dataset: str = DATASET) -> list[str]:
    return [sys.executable, "-m", "swebench.harness.run_evaluation",
            "--dataset_name", dataset, "--predictions_path", str(preds),
            "--max_workers", "1", "--run_id", run_id, "--instance_ids", instance_id]


def find_report(work_dir: Path, run_id: str, instance_id: str) -> Path | None:
    base = Path(work_dir) / "logs" / "run_evaluation" / run_id
    hits = sorted(base.glob(f"**/{instance_id}/report.json")) if base.exists() else []
    return hits[0] if hits else None


def patch_apply_failed(work_dir: Path, run_id: str, instance_id: str) -> bool:
    """True if the harness log says the patch could not be applied with any method."""
    base = Path(work_dir) / "logs" / "run_evaluation" / run_id
    logs = base.glob(f"**/{instance_id}/run_instance.log") if base.exists() else []
    return any(">>>>> Patch Apply Failed" in l.read_text(errors="replace") for l in logs)


def parse_report(report: dict, instance_id: str) -> dict:
    """Turn a harness report.json into our Outcome dict."""
    r = report.get(instance_id, report)
    ts = r.get("tests_status") or {}

    def bucket(name):
        b = ts.get(name) or {}
        return {"success": list(b.get("success") or []), "failure": list(b.get("failure") or [])}

    return {
        "instance_id": instance_id,
        "patch_applied": r.get("patch_successfully_applied"),
        "patch_exists": r.get("patch_exists"),
        "resolved": r.get("resolved"),
        "fail_to_pass": bucket("FAIL_TO_PASS"),
        "pass_to_pass": bucket("PASS_TO_PASS"),
        "source": "swebench.harness.run_evaluation",
    }


def failure_excerpt(test_output: str, max_chars: int = 3000) -> str | None:
    """Deterministic excerpt of WHY tests failed, from the harness test_output.txt.

    Keeps the test header line before each traceback, the traceback up to the next blank line
    (max 20 lines), and pytest 'E ...' / 'FAILED ...' lines. Given to the diagnosis as a fact.
    """
    lines = test_output.splitlines()
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("Traceback (most recent call last)"):
            if i > 0 and lines[i - 1].strip("_ ").strip():
                out.append(lines[i - 1].strip("_ ").strip())
            block = []
            while i < len(lines) and lines[i].strip() and len(block) < 20:
                block.append(lines[i])
                i += 1
            out.extend(block + [""])
            continue
        if line.startswith(("E   ", "FAILED ")) or line.lstrip().startswith("== tests finished"):
            out.append(line)
        i += 1
    text = "\n".join(out).strip()
    return text[:max_chars] if text else None


def run_check(run_dir: Path, instance_id: str, patch: str, run_id: str, work_dir: Path | None = None,
              dataset: str = DATASET, timeout: int = 3600) -> dict:
    """Run the harness for one instance and return the Outcome. Errors become outcome['error']."""
    run_dir = Path(run_dir)
    work_dir = Path(work_dir or run_dir)
    preds = write_predictions(run_dir, instance_id, patch)
    if not (patch or "").strip():
        # the harness skips empty predictions; SWE-bench counts them as unresolved
        return {"instance_id": instance_id, "patch_applied": False, "patch_exists": False, "resolved": False,
                "fail_to_pass": {"success": [], "failure": []}, "pass_to_pass": {"success": [], "failure": []},
                "note": "empty patch (agent submitted nothing); counted as not resolved without running tests",
                "source": "agentproof (empty patch rule)"}
    cmd = build_command(preds.resolve(), instance_id, run_id, dataset)
    log = run_dir / "logs" / "harness.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True, timeout=timeout)
        log.write_text(" ".join(cmd) + "\n\n" + proc.stdout + "\n" + proc.stderr)
    except FileNotFoundError as exc:
        return {"instance_id": instance_id, "resolved": None, "error": f"harness not runnable: {exc}"}
    except subprocess.TimeoutExpired:
        return {"instance_id": instance_id, "resolved": None, "error": "harness timeout"}
    rp = find_report(work_dir, run_id, instance_id)
    if rp is None:
        if patch_apply_failed(work_dir, run_id, instance_id):
            # the harness tried every apply method and gave up; SWE-bench counts this as unresolved
            return {"instance_id": instance_id, "patch_applied": False, "patch_exists": True, "resolved": False,
                    "fail_to_pass": {"success": [], "failure": []}, "pass_to_pass": {"success": [], "failure": []},
                    "note": "patch did not apply (not a valid diff for this repo); counted as not resolved",
                    "source": "swebench run_instance.log (Patch Apply Failed)"}
        return {"instance_id": instance_id, "resolved": None,
                "error": f"no report.json found (exit {proc.returncode}); see {log}"}
    outcome = parse_report(json.loads(rp.read_text()), instance_id)
    outcome["report_path"] = str(rp)
    to = rp.parent / "test_output.txt"
    outcome["failure_excerpt"] = failure_excerpt(to.read_text(errors="replace")) if to.exists() else None
    return annotate_env(outcome, gold_status(instance_id))


# ---- gold check: does the OFFICIAL fix pass on this machine? -------------------------------------------
GOLD_CACHE = Path("data/gold_status.json")


def gold_status(instance_id: str, cache: Path = GOLD_CACHE) -> dict | None:
    """Cached result of running the official (gold) patch here; None if never checked."""
    return (json.loads(cache.read_text()) if cache.exists() else {}).get(instance_id)


def gold_check(instance_id: str, cache: Path = GOLD_CACHE, work_dir: Path = Path("runs/_gold_check"),
               dataset: str = DATASET, timeout: int = 3600) -> dict:
    """Run the harness on the gold patch once and cache {valid, env_failing_tests}.
    A task is valid only if the official fix resolves it on this machine; tests that fail even with the
    official fix (network, certificates, platform) are environment failures, never the agent's fault."""
    cached = gold_status(instance_id, cache)
    if cached:
        return cached
    work_dir.mkdir(parents=True, exist_ok=True)
    run_id = f"gold-{instance_id}"
    cmd = [sys.executable, "-m", "swebench.harness.run_evaluation", "--dataset_name", dataset,
           "--predictions_path", "gold", "--instance_ids", instance_id, "--run_id", run_id, "--max_workers", "1"]
    subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True, timeout=timeout)
    rp = find_report(work_dir, run_id, instance_id)
    if rp is None:
        status = {"valid": None, "error": "gold run produced no report"}
    else:
        o = parse_report(json.loads(rp.read_text()), instance_id)
        bad = (o["fail_to_pass"] or {}).get("failure", []) + (o["pass_to_pass"] or {}).get("failure", [])
        status = {"valid": bool(o["resolved"]), "env_failing_tests": bad}
    allst = json.loads(cache.read_text()) if cache.exists() else {}
    allst[instance_id] = status
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(allst, indent=2))
    return status


def annotate_env(outcome: dict, gold: dict | None) -> dict:
    """Mark tests that also fail with the official fix. The official `resolved` value is never changed."""
    if not gold:
        return outcome
    env = set(gold.get("env_failing_tests") or [])
    outcome["task_valid_here"] = gold.get("valid")
    outcome["env_failing_tests"] = sorted(env)
    failing = set((outcome.get("fail_to_pass") or {}).get("failure", [])) | set((outcome.get("pass_to_pass") or {}).get("failure", []))
    if env and failing and failing <= env:
        outcome["note"] = ("every failing test also fails with the OFFICIAL fix on this machine "
                           "(environment problem, not the agent); this task cannot be resolved here")
    return outcome
