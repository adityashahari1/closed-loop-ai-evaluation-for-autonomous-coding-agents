"""Trajectory compression into evidence windows (prototype of design spec N5).

Keeps: task statement, outcome, all findings, the first 2 and last 3 steps, every edit/test step,
and an evidence window (cited step -2 .. +1) around each finding. Removed stretches become one-line
summaries. Long outputs are cut to head + tail. Budget is in characters (~4 chars per token).
Deterministic: same input -> same output.
"""
from __future__ import annotations

import re

from .report import _EDIT_CMD, _TEST_CMD

DEFAULT_BUDGET_CHARS = 24000 * 4
OUTPUT_HEAD, OUTPUT_TAIL = 600, 400


def _cited_steps(findings: list[dict]) -> set[int]:
    cited = set()
    for f in findings:
        for ev in f.get("evidence", []):
            m = re.match(r"step:(\d+)$", ev)
            if m:
                cited.add(int(m.group(1)))
    return cited


def select_steps(traj: dict, findings: list[dict]) -> list[int]:
    steps = traj.get("steps", [])
    seqs = [s["seq"] for s in steps]
    if not seqs:
        return []
    keep = set(seqs[:2]) | set(seqs[-3:])
    for s in steps:
        cmd = (s.get("action") or {}).get("input") or ""
        if _EDIT_CMD.search(cmd) or _TEST_CMD.search(cmd):
            keep.add(s["seq"])
    for c in _cited_steps(findings):
        keep.update(range(c - 2, c + 2))
    return sorted(k for k in keep if k in set(seqs))


def _short(text: str | None, head: int = OUTPUT_HEAD, tail: int = OUTPUT_TAIL) -> str:
    text = text or ""
    if len(text) <= head + tail:
        return text
    return text[:head] + f"\n...[{len(text) - head - tail} chars cut]...\n" + text[-tail:]


def compress(traj: dict, outcome: dict | None, findings: list[dict],
             budget_chars: int = DEFAULT_BUDGET_CHARS) -> dict:
    """Return the diagnosis input: {task, outcome, findings, steps:[...], summaries:[...], stats}."""
    steps = {s["seq"]: s for s in traj.get("steps", [])}
    keep = select_steps(traj, findings)
    head, tail = OUTPUT_HEAD, OUTPUT_TAIL
    while True:
        out_steps, summaries, prev = [], [], 0
        for seq in keep:
            if seq - prev > 1:
                summaries.append(f"steps {prev + 1}-{seq - 1}: {seq - prev - 1} step(s) omitted")
            s = steps[seq]
            out_steps.append({
                "seq": seq,
                "thought": _short(s.get("thought"), head, tail),
                "command": (s.get("action") or {}).get("input"),
                "exit_code": (s.get("observation") or {}).get("exit_code"),
                "output": _short((s.get("observation") or {}).get("output"), head, tail),
            })
            prev = seq
        if steps and max(steps) > prev:
            summaries.append(f"steps {prev + 1}-{max(steps)}: {max(steps) - prev} step(s) omitted")
        result = {
            "task": {"instance_id": traj["run"]["task"]["instance_id"],
                     "statement": _short(traj["run"]["task"].get("statement"), 3000, 1000)},
            "outcome": outcome,
            "findings": findings,
            "final_patch": _short(traj["run"].get("final_patch"), 3000, 1000),
            "steps": out_steps,
            "summaries": summaries,
        }
        size = len(str(result))
        if size <= budget_chars or head <= 50:
            result["stats"] = {"original_steps": len(steps), "kept_steps": len(out_steps), "chars": size}
            return result
        head, tail = head // 2, tail // 2
