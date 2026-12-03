"""Run mini-swe-agent on one SWE-bench Verified task and collect its artifacts (sandbox mode, prototype).

Wraps:  mini-extra swebench-single --subset verified --split test --model <m> -i <id> -o <traj> --exit-immediately
        -c swebench.yaml -c agent.step_limit=<n> -c agent.cost_limit=<usd>
Verified with mini-swe-agent 2.4.6 (tool-call trajectory format). mini-swe-agent runs the task inside
the task's Docker image (docker.io/swebench/sweb.eval.x86_64.<id>; runs on Apple Silicon via Rosetta). The model API key must be in the
environment (e.g. ANTHROPIC_API_KEY / OPENAI_API_KEY); it is never written to the run folder.
Planned additions: LiteLLM proxy logging, command logger, per-step git snapshots, limits from configs/agentproof.yaml.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_LIMITS = {"max_steps": 60, "max_cost_usd": 1.0}   # small on purpose for the prototype


def build_command(instance_id: str, model: str, traj_path: Path, subset: str = "verified",
                  split: str = "test", limits: dict | None = None, extra: list[str] | None = None) -> list[str]:
    lim = {**DEFAULT_LIMITS, **(limits or {})}
    exe = shutil.which("mini-extra") or "mini-extra"
    cmd = [exe, "swebench-single", "--subset", subset, "--split", split, "--model", model,
           "-i", instance_id, "-o", str(traj_path), "--exit-immediately",
           "-c", "swebench.yaml", "-c", "agent.mode=yolo",   # no interactive confirmation
           "-c", f"agent.step_limit={lim['max_steps']}",
           "-c", f"agent.cost_limit={lim['max_cost_usd']}",
           # per-request timeout: a hung provider connection must fail (and be retried), not block forever
           "-c", "model.model_kwargs.timeout=300"]
    return cmd + (extra or [])


def run(instance_id: str, model: str, runs_dir: Path = Path("runs"), run_id: str | None = None,
        limits: dict | None = None, extra: list[str] | None = None, timeout: int = 7200,
        lessons: list[dict] | None = None) -> Path:
    """Run the agent; `lessons` (memory notes) are delivered in the task prompt (see deliver.py)."""
    run_id = run_id or f"r-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    run_dir = Path(runs_dir) / run_id
    raw_dir = run_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    traj_path = raw_dir / f"{instance_id}.traj.json"
    extra = list(extra or [])
    if lessons:
        from .deliver import write_agent_config
        overlay = write_agent_config(lessons, run_dir / "delivery" / "agent_lessons.yaml")
        extra += ["-c", str(overlay)]
    cmd = build_command(instance_id, model, traj_path, limits=limits, extra=extra)
    meta = {"run_id": run_id, "instance_id": instance_id, "model": model, "command": cmd,
            "lessons_delivered": [l["id"] for l in lessons or []],
            "started_at": datetime.now(timezone.utc).isoformat()}
    log = run_dir / "logs" / "agent.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    # free / new models often have no price entry in LiteLLM; do not fail the run on that
    env.setdefault("MSWEA_COST_TRACKING", "ignore_errors")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env,
                              stdin=subprocess.DEVNULL)
        log.write_text(proc.stdout + "\n" + proc.stderr)
        returncode = proc.returncode
    except subprocess.TimeoutExpired as exc:   # keep whatever trajectory mini-swe-agent saved so far
        log.write_text(f"wall-clock timeout after {timeout}s\n" + (exc.stdout or b"").decode(errors="replace")
                       if isinstance(exc.stdout, bytes) else f"wall-clock timeout after {timeout}s\n{exc.stdout or ''}")
        returncode = "timeout"
    meta.update({"ended_at": datetime.now(timezone.utc).isoformat(), "exit_code": returncode,
                 "traj_found": traj_path.exists()})
    (run_dir / "run_meta.json").write_text(json.dumps(meta, indent=2))
    if not traj_path.exists():
        raise RuntimeError(f"mini-swe-agent produced no trajectory (exit {returncode}); see {log}")
    return run_dir
