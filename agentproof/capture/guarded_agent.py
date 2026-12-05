"""Runtime guardrails for mini-swe-agent: enforced by code, not given as advice.

Our own diagnoses kept producing the same process lesson ("reserve the last steps to create the patch
and submit"), and prompt-only lessons did not reliably change behavior. These guardrails turn that
learned lesson into checks the agent cannot ignore (the next step after prompt-level guardrails such
as AgentGuard, which "do not intercept actions"):

1. Budget warning   - near the step limit, the command output tells the agent how many steps are left
                      and what to do (create patch.txt with git diff, then submit).
2. Submission check - a submission that is not a unified diff (e.g. an `|| echo "patch.txt not found"`
                      fallback) is refused once or twice with an explanation, instead of ending the run
                      with a patch that cannot be applied.
3. Auto-submit      - when the step limit is reached, the current `git diff` of non-test files is
                      submitted (SWE-agent's "autosubmit"). The exit status is `AutoSubmitted`, so these
                      runs are always reported separately from runs the agent submitted itself.

Every guardrail action is logged in the raw trajectory under info.guard_events.
Use: mini-extra ... -c agent.agent_class=agentproof.capture.guarded_agent.GuardedAgent
"""
from __future__ import annotations

import re

from minisweagent.agents.interactive import InteractiveAgent, InteractiveAgentConfig
from minisweagent.exceptions import InterruptAgentFlow, Submitted

AGENT_CLASS = "agentproof.capture.guarded_agent.GuardedAgent"

# git diff of tracked, non-test source files (untracked scratch files are never included)
DIFF_CMD = ("git -c core.fileMode=false diff -- . "
            "':(exclude,glob)**/tests/**' ':(exclude,glob)**/test_*.py' ':(exclude,glob)**/*_test.py' "
            "':(exclude,glob)testing/**' ':(exclude,glob)**/conftest.py' ':(exclude)patch.txt'")

WARN = ("\n\n<budget_warning>You have {left} step(s) left before the run is stopped. If your fix is in "
        "place, stop exploring now: run `git diff -- <source files you changed> > patch.txt`, check it, "
        "then submit with `echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt`.</budget_warning>")

REJECT = ("Submission refused by a guardrail: what you submitted is not a unified diff, so it could not be "
          "applied and would be scored as a failure. It started with:\n{preview}\n"
          "Create the patch first, as a separate command: `git diff -- <source files you changed> > patch.txt`, "
          "check that it shows `--- a/` and `+++ b/` headers, then submit again with "
          "`echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt`.")


def looks_like_patch(text: str) -> bool:
    """A unified diff: has a file header pair and at least one hunk."""
    t = text or ""
    return bool(re.search(r"^(diff --git |--- )", t, re.M)) and "+++ " in t and "@@" in t


class GuardedAgentConfig(InteractiveAgentConfig):
    guard_budget_warning: int = 10        # start warning when this many steps are left (0 = off)
    guard_validate_submission: bool = True
    guard_max_rejections: int = 2
    guard_autosubmit: bool = True


class AutoSubmitted(InterruptAgentFlow):
    """Run ended at the step limit; the current diff was submitted by the guardrail."""


class GuardedAgent(InteractiveAgent):
    def __init__(self, *args, config_class=GuardedAgentConfig, **kwargs):
        super().__init__(*args, config_class=config_class, **kwargs)
        self.guard_events: list[dict] = []
        self._rejections = 0
        self._raw_execute = self.env.execute
        self.env.execute = self._guarded_execute       # wrap: the agent flow itself is unchanged

    def _event(self, kind: str, **data) -> None:
        self.guard_events.append({"kind": kind, "step": self.n_calls, **data})

    def _steps_left(self) -> int | None:
        lim = self.config.step_limit
        return lim - self.n_calls if lim > 0 else None

    def _guarded_execute(self, action: dict, *args, **kwargs) -> dict:
        try:
            out = self._raw_execute(action, *args, **kwargs)
        except Submitted as e:
            sub = (e.messages[0].get("extra") or {}).get("submission", "")
            if (self.config.guard_validate_submission and not looks_like_patch(sub)
                    and self._rejections < self.config.guard_max_rejections):
                self._rejections += 1
                self._event("submission_refused", preview=sub[:200])
                preview = (sub.strip()[:200] or "(empty)")
                return {"output": REJECT.format(preview=preview), "returncode": 1, "exception_info": ""}
            raise
        left = self._steps_left()
        w = self.config.guard_budget_warning
        if w and left is not None and 0 < left <= w and (left == w or left <= 5):
            out = dict(out)
            out["output"] = (out.get("output") or "") + WARN.format(left=left)
            self._event("budget_warning", steps_left=left)
        return out

    def query(self) -> dict:
        lim = self.config.step_limit
        if self.config.guard_autosubmit and 0 < lim <= self.n_calls:
            diff = (self._raw_execute({"command": DIFF_CMD}).get("output") or "")
            if looks_like_patch(diff):
                self._event("autosubmit", patch_chars=len(diff))
                raise AutoSubmitted({"role": "exit", "content": diff,
                                     "extra": {"exit_status": "AutoSubmitted", "submission": diff}})
            self._event("autosubmit_skipped", reason="no source changes")
        return super().query()

    def serialize(self, *extra_dicts) -> dict:
        return super().serialize({"info": {"guard_events": self.guard_events}}, *extra_dicts)
