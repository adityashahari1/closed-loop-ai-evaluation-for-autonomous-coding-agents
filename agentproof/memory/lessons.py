"""Experience memory, prototype (design spec N7). A small JSON file, not SQLite yet.

Lifecycle (decision D9): candidate -> probation -> accepted | rejected; accepted -> retired.
Merge rule and retrieval method are deliberately simple and configurable (decision D8):
  * near-duplicate candidates (token Jaccard >= merge_threshold) are merged; support += 1
  * retrieval ranks accepted notes by token overlap between trigger+content and the task statement
Lessons are untrusted text: they are only ever delivered as advice and can never grant permissions.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path(os.environ.get("AGENTPROOF_LESSONS", "data/memory/lessons.json"))
STATUSES = {"candidate", "probation", "accepted", "rejected", "retired"}
_TOKEN = re.compile(r"[a-z0-9_]+")


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall((text or "").lower()) if len(t) > 2}


def jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


class LessonStore:
    def __init__(self, path: Path | None = None, merge_threshold: float = 0.8):
        # AGENTPROOF_LESSONS lets an experiment use its own store
        self.path = Path(path or os.environ.get("AGENTPROOF_LESSONS") or DEFAULT_PATH)
        self.merge_threshold = merge_threshold
        self.lessons: list[dict] = json.loads(self.path.read_text()) if self.path.exists() else []

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.lessons, indent=2, ensure_ascii=False))

    def get(self, lesson_id: str) -> dict:
        for l in self.lessons:
            if l["id"] == lesson_id:
                return l
        raise KeyError(f"no lesson {lesson_id}")

    def add_candidate(self, lesson: dict, source_run: str, scope_value: dict | None = None,
                      source_task: str | None = None) -> dict:
        """Add a verified candidate lesson, or merge it into a near-duplicate (support += 1)."""
        text = f"{lesson.get('trigger', '')} {lesson['content']}"
        for l in self.lessons:
            if l["type"] == lesson["type"] and l["status"] != "rejected" and \
                    jaccard(text, f"{l['trigger']} {l['content']}") >= self.merge_threshold:
                if source_run not in l["source_runs"]:
                    l["source_runs"].append(source_run)
                    l["support"] += 1
                if source_task and source_task not in l.setdefault("source_tasks", []):
                    l["source_tasks"].append(source_task)
                return l
        new = {"id": f"L-{len(self.lessons) + 1:04d}", "type": lesson["type"],
               "scope": {"level": lesson.get("scope", "global"), **(scope_value or {})},
               "trigger": lesson.get("trigger", ""), "content": lesson["content"],
               "status": "candidate", "version": 1, "support": 1, "source_runs": [source_run],
               "source_tasks": [source_task] if source_task else [],
               "gate_history": [], "created_at": datetime.now(timezone.utc).isoformat()}
        self.lessons.append(new)
        return new

    def set_status(self, lesson_id: str, status: str, evidence: dict | None = None) -> dict:
        if status not in STATUSES:
            raise ValueError(status)
        l = self.get(lesson_id)
        l["status"] = status
        if evidence:
            l["gate_history"].append(evidence)
        return l

    def select(self, statement: str, k: int = 5, repo: str | None = None,
               statuses: tuple[str, ...] = ("accepted",), types: tuple[str, ...] = ("note",),
               exclude_task: str | None = None, levels: tuple[str, ...] | None = None) -> list[dict]:
        """At most k lessons for a new run: right status/type, matching scope, ranked by similarity.
        `exclude_task` drops lessons learned on that task (leave-one-task-out, no answer leakage).
        `levels` keeps only these scope levels (e.g. general ones: agent, global, lang)."""
        pool = [l for l in self.lessons if l["status"] in statuses and l["type"] in types
                and (l["scope"].get("level") != "repo" or l["scope"].get("repo") in (None, repo))
                and (levels is None or l["scope"].get("level") in levels)
                and not (exclude_task and exclude_task in l.get("source_tasks", []))]
        stmt = _tokens(statement)
        pool.sort(key=lambda l: (-len(stmt & _tokens(f"{l['trigger']} {l['content']}")), -l["support"], l["id"]))
        return pool[:k]
