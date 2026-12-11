"""Side-by-side efficiency + outcome comparison of runs (no LLM; reads run folders only).

Per run: resolved, fail-to-pass / pass-to-pass counts, steps, model calls, prompt / completion tokens
(summed from the per-call usage that mini-swe-agent stores in the raw trajectory), wall-clock minutes,
findings. Unknown values stay None.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


def _load(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def metrics(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    traj = _load(run_dir / "trajectory.json") or {}
    outcome = _load(run_dir / "outcome.json") or {}
    findings = _load(run_dir / "findings.json") or []
    meta = _load(run_dir / "run_meta.json") or {}
    raw = next(iter(sorted((run_dir / "raw").glob("*.traj.json"))), None)
    calls = prompt = completion = 0
    if raw:
        for m in json.loads(raw.read_text()).get("messages", []):
            if m.get("role") != "assistant":
                continue
            calls += 1
            u = ((m.get("extra") or {}).get("response") or {}).get("usage") or {}
            prompt += u.get("prompt_tokens") or 0
            completion += u.get("completion_tokens") or 0
    minutes = None
    if meta.get("started_at") and meta.get("ended_at"):
        minutes = round((datetime.fromisoformat(meta["ended_at"]) - datetime.fromisoformat(meta["started_at"])).total_seconds() / 60, 1)
    f2p, p2p = outcome.get("fail_to_pass") or {}, outcome.get("pass_to_pass") or {}
    cnt = lambda d: f"{len(d.get('success', []))}/{len(d.get('success', [])) + len(d.get('failure', []))}" if d else None
    return {"run": run_dir.name, "resolved": outcome.get("resolved"), "fail_to_pass": cnt(f2p), "pass_to_pass": cnt(p2p),
            "steps": len(traj.get("steps", [])) or None, "termination": (traj.get("run") or {}).get("termination_reason"),
            "model_calls": calls or None, "prompt_tokens": prompt or None, "completion_tokens": completion or None,
            "total_tokens": (prompt + completion) or None, "minutes": minutes,
            "findings": [f"{f['severity']}:{f.get('rule')}" for f in findings], "lessons": meta.get("lessons_delivered", [])}


def table(runs: list[Path]) -> str:
    rows = [metrics(r) for r in runs]
    keys = ["resolved", "fail_to_pass", "pass_to_pass", "steps", "termination", "model_calls", "prompt_tokens",
            "completion_tokens", "total_tokens", "minutes", "findings", "lessons"]
    head = "| metric | " + " | ".join(r["run"] for r in rows) + " |"
    out = [head, "|" + "---|" * (len(rows) + 1)]
    for k in keys:
        out.append(f"| {k} | " + " | ".join(str(r[k]) if r[k] not in (None, []) else "—" for r in rows) + " |")
    return "\n".join(out)
