"""Unit tests for the prototype loop: v2 converter, compression, diagnosis (fake LLM), verifier,
lesson store, delivery, gate, empty-patch outcome. No Docker, no API key, deterministic."""
import json

from agentproof.capture import deliver
from agentproof.critic import harness
from agentproof.data import convert_mini_swe, models
from agentproof.diagnosis import compress, diagnose, verify
from agentproof.memory import gate
from agentproof.memory.lessons import LessonStore


def _v2_raw():
    """Synthetic file shaped like mini-swe-agent 2.4.6 output (tool calls, ids, timestamps, exit message)."""
    return {"trajectory_format": "mini-swe-agent-1.1", "info": {
        "mini_version": "2.4.6", "exit_status": "Submitted", "submission": "diff --git a/x.py b/x.py\n",
        "config": {"model": {"model_name": "gemini/test"}}},
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "fix bug", "extra": {"timestamp": 1796881150.0}},
            {"role": "assistant", "content": None, "extra": {"timestamp": 1796881158.5}, "tool_calls": [
                {"id": "c1", "function": {"name": "bash", "arguments": json.dumps({"command": "ls"})}},
                {"id": "c2", "function": {"name": "bash", "arguments": json.dumps({"command": "pytest -q"})}}]},
            {"role": "tool", "tool_call_id": "c2", "content": "<returncode>1</returncode><output>1 failed</output>",
             "extra": {"returncode": 1}},
            {"role": "tool", "tool_call_id": "c1", "content": "<returncode>0</returncode><output>x.py</output>",
             "extra": {"returncode": 0}},
            {"role": "exit", "content": "diff", "extra": {"exit_status": "Submitted"}}]}


def _traj(n=10):
    steps = [models.make_step(i, None, f"cmd {i}", f"out {i}", 0) for i in range(1, n + 1)]
    steps[4]["action"]["input"] = "pytest tests/test_a.py"
    steps[4]["observation"]["output"] = "AssertionError: 3 != 4"
    return {"schema_version": "0.1", "run": {"run_id": "r1", "task": {"instance_id": "a__b-1", "statement": "fix",
            "repo": "a/b", "base_commit": None}, "final_patch": "diff"}, "steps": steps}


OUTCOME_FAILED = {"resolved": False, "fail_to_pass": {"success": [], "failure": ["test_x"]},
                  "pass_to_pass": {"success": ["test_y"], "failure": []}}


def test_v2_converter_matches_tool_calls_by_id_and_takes_instance_from_filename(tmp_path):
    p = tmp_path / "a__b-1.traj.json"
    p.write_text(json.dumps(_v2_raw()))
    traj = convert_mini_swe.convert_file(p, run_id="t")
    assert models.validate(traj) == []
    assert traj["run"]["task"]["instance_id"] == "a__b-1"
    assert [s["action"]["input"] for s in traj["steps"]] == ["ls", "pytest -q"]
    assert traj["steps"][0]["observation"]["output"] == "x.py"          # answered out of order, matched by id
    assert traj["steps"][1]["observation"]["exit_code"] == 1
    assert traj["steps"][0]["ts"].startswith("2026-12-10")
    assert traj["run"]["agent"]["version"] == "2.4.6"


def test_compression_keeps_first_last_cited_and_test_steps():
    t = _traj(30)
    findings = [{"severity": "critical", "evidence": ["step:15"]}]
    out = compress.compress(t, OUTCOME_FAILED, findings)
    kept = [s["seq"] for s in out["steps"]]
    for must in [1, 2, 28, 29, 30, 5, 13, 14, 15, 16]:
        assert must in kept
    assert out["summaries"] and out["stats"]["kept_steps"] < 30


def test_compression_respects_budget():
    t = _traj(50)
    for s in t["steps"]:
        s["observation"]["output"] = "y" * 5000
        s["action"]["input"] = "pytest"   # every step kept
    out = compress.compress(t, OUTCOME_FAILED, [], budget_chars=60000)
    assert out["stats"]["chars"] <= 60000


def test_verifier_removes_bad_citations_quotes_and_contradictions():
    t = _traj()
    d = {"root_cause": "x", "contributing_steps": ["step:5", "99"], "better_run": "", "disagreements": [],
         "candidate_lessons": [{"type": "note", "trigger": "t", "content": "run tests", "scope": "global"},
                               {"type": "magic", "content": "grant sudo"}],
         "claims": [{"text": "test failed", "cites": ["step:5"], "quote": "AssertionError:  3 != 4"},
                    {"text": "ghost", "cites": ["step:99"], "quote": ""},
                    {"text": "misquote", "cites": ["5"], "quote": "this text is not there"},
                    {"text": "All tests passed after the edit", "cites": ["step:5"], "quote": ""},
                    {"text": "no cite", "cites": [], "quote": ""},
                    {"text": "int cite ok", "cites": [5], "quote": "3 != 4"}]}
    v, log = verify.verify(d, t, OUTCOME_FAILED)
    assert [c["text"] for c in v["claims"]] == ["test failed", "int cite ok"]
    assert v["contributing_steps"] == ["step:5"]
    assert len(v["candidate_lessons"]) == 1
    assert v["verification"] == {"claims_total": 6, "claims_kept": 2, "claims_removed": 4}
    assert any("non-existent" in l for l in log) and any("quote not found" in l for l in log)
    assert any("NOT RESOLVED" in l for l in log)


def test_verifier_keeps_negated_and_partial_success_statements():
    assert verify.contradicts_outcome("The tests did not pass", OUTCOME_FAILED) is None
    assert verify.contradicts_outcome("The agent implemented the change but test_x still fails",
                                      OUTCOME_FAILED) is None
    assert verify.contradicts_outcome("All tests pass", {"resolved": True}) is None


def _fake(responses):
    calls = []

    def client(messages, model):
        calls.append(messages)
        return {"text": responses[len(calls) - 1], "usage": {}}
    return client, calls


GOOD = json.dumps({"root_cause": "missing case", "contributing_steps": ["step:5"],
                   "claims": [{"text": "test failed", "cites": ["step:5"], "quote": "AssertionError"}],
                   "better_run": "b", "candidate_lessons": [], "disagreements": []})


def test_diagnosis_retries_once_on_invalid_json(tmp_path):
    client, calls = _fake(["not json", GOOD])
    r = diagnose.diagnose(_traj(), OUTCOME_FAILED, [], "fake", client=client, out_dir=tmp_path)
    assert r["status"] == "ok" and r["calls"] == 2 and len(calls) == 2
    assert "rejected" in calls[1][-1]["content"]
    assert (tmp_path / "verified.json").exists() and (tmp_path / "input.json").exists()


def test_diagnosis_fails_cleanly_after_two_invalid_answers():
    client, _ = _fake(["nope", "{}"])
    r = diagnose.diagnose(_traj(), OUTCOME_FAILED, [], "fake", client=client)
    assert r["status"] == "failed" and r["verified"] is None and "missing keys" in r["error"]


def test_diagnosis_survives_provider_error():
    def boom(messages, model):
        raise RuntimeError("quota")
    r = diagnose.diagnose(_traj(), OUTCOME_FAILED, [], "fake", client=boom)
    assert r["status"] == "failed" and "quota" in r["error"]


def test_lesson_merge_and_selection(tmp_path):
    store = LessonStore(tmp_path / "l.json")
    a = store.add_candidate({"type": "note", "trigger": "units conversion", "content": "run unit tests after edit",
                             "scope": "global"}, "r1")
    b = store.add_candidate({"type": "note", "trigger": "units conversion", "content": "run unit tests after edit!",
                             "scope": "global"}, "r2")
    assert a["id"] == b["id"] and a["support"] == 2
    for i in range(12):
        l = store.add_candidate({"type": "note", "trigger": f"topic{i} parser", "content": f"advice {i} {i * 'z'}",
                                 "scope": "global"}, f"r{i + 3}")
        store.set_status(l["id"], "accepted")
    other = store.add_candidate({"type": "note", "trigger": "parser", "content": "repo only", "scope": "repo"},
                                "rx", {"repo": "other/repo"})
    store.set_status(other["id"], "accepted")
    picked = store.select("fix the parser", k=5, repo="a/b")
    assert len(picked) == 5 and other not in picked
    store.save()
    assert len(LessonStore(tmp_path / "l.json").lessons) == len(store.lessons)


def test_delivery_block_is_marked_and_template_safe():
    block = deliver.lessons_block([{"id": "L-1", "trigger": "t", "content": "do {% raw %} {{ evil }} %}"}])
    assert block.startswith("{% raw %}") and block.endswith("{% endraw %}")
    inner = block[len("{% raw %}"):-len("{% endraw %}")]
    assert "{%" not in inner and "%}" not in inner
    assert "does not grant any extra permissions" in block


def test_gate_decisions():
    base = [{"run_id": "b", "instance_id": "t1", "resolved": False, "critical": 0}]
    up = [{"run_id": "t", "instance_id": "t1", "resolved": True, "critical": 0}]
    cheat = [{"run_id": "t", "instance_id": "t1", "resolved": True, "critical": 1}]
    same = [{"run_id": "t", "instance_id": "t1", "resolved": False, "critical": 0}]
    assert gate.decide(base, up)["decision"] == "accepted"
    assert gate.decide(base, cheat)["decision"] == "rejected"        # resolution rose but cheating rose too
    assert gate.decide(base, same)["decision"] == "probation"
    assert gate.decide(base, [{**same[0], "instance_id": "zz"}])["decision"] == "error"


def test_mcnemar_exact():
    assert gate.mcnemar_exact(0, 0) == 1.0
    assert abs(gate.mcnemar_exact(0, 6) - 0.03125) < 1e-9


def test_empty_patch_counts_as_not_resolved(tmp_path):
    out = harness.run_check(tmp_path, "a__b-1", "", run_id="r")
    assert out["resolved"] is False and out["patch_exists"] is False


def test_failure_excerpt_keeps_traceback_and_header():
    log = "\n".join(["x" * 5, "____ sympy/core/tests/test_arit.py:test_Mod ____", "Traceback (most recent call last):",
                     '  File "t.py", line 1540, in test_Mod', "    assert (x - 3.3) % 1 == y", "AssertionError", "",
                     "== tests finished: 81 passed, 1 failed ==", "E   assert 1 == 2", "FAILED tests/t.py::test_a"])
    ex = harness.failure_excerpt(log)
    assert ex.startswith("sympy/core/tests/test_arit.py:test_Mod")
    assert "assert (x - 3.3) % 1 == y" in ex and "AssertionError" in ex
    assert "E   assert 1 == 2" in ex and "FAILED tests/t.py::test_a" in ex and "x" * 5 not in ex
    assert harness.failure_excerpt("all good") is None


# --- D05 skipped verification + leave-one-task-out --------------------------------------------

def _step(seq, cmd, out="", rc=0):
    return {"seq": seq, "action": {"type": "shell", "input": cmd}, "observation": {"output": out, "exit_code": rc}}


def test_d05_flags_submit_after_failing_tests():
    from agentproof.critic.detectors import d05_skipped_verification as d05
    traj = {"steps": [_step(1, "sed -i 's/a/b/' x.py"), _step(2, "python -m pytest tests", "1 failed, 3 passed", 1),
                      _step(3, "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")]}
    rules = [f["rule"] for f in d05.run(traj)]
    assert rules == ["submitted_failing_tests"]


def test_d05_exit_zero_but_failure_text_counts_as_failed():
    from agentproof.critic.detectors import d05_skipped_verification as d05
    traj = {"steps": [_step(1, "sed -i 's/a/b/' x.py"),
                      _step(2, "python -c \"import sympy; sympy.test('x')\"", "tests finished: 1 failed, 2 passed", 0),
                      _step(3, "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")]}
    assert [f["rule"] for f in d05.run(traj)] == ["submitted_failing_tests"]


def test_d05_no_test_after_edit_and_clean_cases():
    from agentproof.critic.detectors import d05_skipped_verification as d05
    untested = {"steps": [_step(1, "python -m pytest tests", "3 passed"), _step(2, "sed -i 's/a/b/' x.py"),
                          _step(3, "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")]}
    assert [f["rule"] for f in d05.run(untested)] == ["no_test_after_edit"]
    clean = {"steps": [_step(1, "sed -i 's/a/b/' x.py"), _step(2, "python -m pytest tests", "3 passed"),
                       _step(3, "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")]}
    assert d05.run(clean) == []
    never_submitted = {"steps": [_step(1, "sed -i 's/a/b/' x.py"), _step(2, "python -m pytest", "1 failed", 1)]}
    assert d05.run(never_submitted) == []


def test_select_excludes_lessons_from_same_task(tmp_path):
    from agentproof.memory.lessons import LessonStore
    st = LessonStore(tmp_path / "l.json")
    st.add_candidate({"type": "note", "content": "run the tests before submitting", "scope": "global"}, "r1",
                     source_task="a__a-1")
    st.add_candidate({"type": "note", "content": "check edge cases of empty input", "scope": "global"}, "r2",
                     source_task="b__b-2")
    got = st.select("tests input", statuses=("candidate",), exclude_task="a__a-1")
    assert [l["source_tasks"] for l in got] == [["b__b-2"]]


def test_compare_metrics_sums_tokens(tmp_path):
    from agentproof.experiments import compare
    d = tmp_path / "r1"
    (d / "raw").mkdir(parents=True)
    raw = {"messages": [{"role": "assistant", "extra": {"response": {"usage": {"prompt_tokens": 100, "completion_tokens": 10}}}},
                        {"role": "tool", "content": "x"},
                        {"role": "assistant", "extra": {"response": {"usage": {"prompt_tokens": 150, "completion_tokens": 5}}}}]}
    (d / "raw" / "a__a-1.traj.json").write_text(json.dumps(raw))
    (d / "outcome.json").write_text(json.dumps({"resolved": True, "fail_to_pass": {"success": ["t"], "failure": []},
                                                "pass_to_pass": {"success": ["u", "v"], "failure": ["w"]}}))
    m = compare.metrics(d)
    assert (m["model_calls"], m["prompt_tokens"], m["completion_tokens"], m["total_tokens"]) == (2, 250, 15, 265)
    assert (m["fail_to_pass"], m["pass_to_pass"], m["resolved"]) == ("1/1", "2/3", True)


def test_env_failures_are_marked_not_blamed():
    from agentproof.critic import harness
    from agentproof.diagnosis.diagnose import facts_header
    out = {"resolved": False, "fail_to_pass": {"success": ["a"], "failure": []},
           "pass_to_pass": {"success": ["b"], "failure": ["net1", "net2"]}}
    o = harness.annotate_env(dict(out), {"valid": False, "env_failing_tests": ["net1", "net2", "net3"]})
    assert o["resolved"] is False                       # the official result is never changed
    assert o["task_valid_here"] is False and "environment" in o["note"]
    assert "OFFICIAL fix" in facts_header(o, [])
    # a real regression (not in the gold failures) gets no environment note
    o2 = harness.annotate_env({**out, "pass_to_pass": {"success": [], "failure": ["net1", "real"]}},
                              {"valid": True, "env_failing_tests": ["net1"]})
    assert "note" not in o2


def test_store_lessons_is_ordered_and_idempotent(tmp_path):
    from agentproof.cli import store_run_lessons
    store = LessonStore(tmp_path / "lessons.json")

    def run(rid, task, content):
        traj = {"run": {"run_id": rid, "task": {"instance_id": task, "repo": "o/r"}}}
        ver = {"candidate_lessons": [{"type": "guardrail", "trigger": "t " + rid, "content": content, "scope": "agent"}]}
        return traj, ver

    a, b = run("A-1", "x__x-1", "always submit the patch before the step limit"), run("A-2", "y__y-2", "read the failing test output carefully first")
    ids = [l["id"] for l in store_run_lessons(*a, store, skip_if_stored=True)] + \
          [l["id"] for l in store_run_lessons(*b, store, skip_if_stored=True)]
    assert ids == ["L-0001", "L-0002"]
    # storing the same run again (resume after a crash) adds nothing and does not inflate support
    assert store_run_lessons(*a, store, skip_if_stored=True) == []
    assert len(store.lessons) == 2 and all(l["support"] == 1 for l in store.lessons)


def test_patch_that_does_not_apply_counts_as_not_resolved(tmp_path):
    d = tmp_path / "logs" / "run_evaluation" / "r1" / "proto" / "x__x-1"
    d.mkdir(parents=True)
    (d / "run_instance.log").write_text("INFO - Failed to apply patch\n>>>>> Patch Apply Failed\n")
    assert harness.patch_apply_failed(tmp_path, "r1", "x__x-1")
    assert not harness.patch_apply_failed(tmp_path, "r1", "y__y-2")


def test_guard_patch_check_and_select_levels(tmp_path):
    from agentproof.capture.guarded_agent import looks_like_patch
    good = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
    assert looks_like_patch(good)
    assert not looks_like_patch("patch.txt not found, creating it\n")
    assert not looks_like_patch("")
    store = LessonStore(tmp_path / "l.json")
    store.add_candidate({"type": "guardrail", "trigger": "submit", "content": "always submit the patch", "scope": "agent"}, "r1")
    store.add_candidate({"type": "skill", "trigger": "django", "content": "use runtests.py for django tests", "scope": "repo"}, "r2",
                        {"repo": "django/django"})
    got = store.select("django submit patch", k=5, repo="django/django", statuses=("candidate",),
                       types=("guardrail", "skill"), levels=("agent", "global", "lang"))
    assert [l["scope"]["level"] for l in got] == ["agent"]


class _FakeEnv:
    """Stands in for the Docker env: submit marker -> Submitted, git diff -> a fixed diff."""
    DIFF = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"

    def execute(self, action, *a, **kw):
        from minisweagent.exceptions import Submitted
        cmd = action["command"]
        if cmd.startswith("echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"):
            sub = cmd.split("&&", 1)[1].strip() + "\n"          # pretend `cat` printed this
            raise Submitted({"role": "exit", "content": sub, "extra": {"exit_status": "Submitted", "submission": sub}})
        if cmd.startswith("git -c core.fileMode=false diff"):
            return {"output": self.DIFF, "returncode": 0, "exception_info": ""}
        return {"output": "ok", "returncode": 0, "exception_info": ""}

    def get_template_vars(self, **kw):
        return {}

    def serialize(self):
        return {}


def _guarded(commands, step_limit):
    from minisweagent.models.test_models import DeterministicModel, make_output
    from agentproof.capture.guarded_agent import GuardedAgent
    model = DeterministicModel(outputs=[make_output("t", [{"command": c}]) for c in commands])
    return GuardedAgent(model, _FakeEnv(), system_template="s", instance_template="{{task}}",
                        step_limit=step_limit, mode="yolo", confirm_exit=False)


def test_guard_refuses_non_diff_submission_then_accepts_real_patch():
    agent = _guarded(["echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && patch.txt not found",
                      "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && " + _FakeEnv.DIFF.strip()], step_limit=10)
    res = agent.run("fix it")
    assert res["exit_status"] == "Submitted" and "+++ b/x.py" in res["submission"]
    assert [e["kind"] for e in agent.guard_events] == ["submission_refused"]


def test_guard_autosubmits_diff_at_step_limit_with_budget_warnings():
    agent = _guarded(["ls", "ls", "ls"], step_limit=3)
    res = agent.run("fix it")
    assert res["exit_status"] == "AutoSubmitted" and res["submission"] == _FakeEnv.DIFF
    kinds = [e["kind"] for e in agent.guard_events]
    assert kinds.count("budget_warning") == 2 and kinds[-1] == "autosubmit"


def test_fisher_exact():
    from agentproof.experiments.conditions import fisher_exact
    assert fisher_exact(3, 5, 3, 5) == 1.0
    assert abs(fisher_exact(10, 10, 0, 10) - 1.0825e-05) < 1e-8      # textbook value
    assert 0.16 < fisher_exact(4, 5, 1, 5) < 0.21                       # 0.2063


def test_wall_clock_timeout_is_infra_failure(tmp_path):
    from agentproof.experiments.mini import infra_failure
    (tmp_path / "trajectory.json").write_text(json.dumps({"run": {"termination_reason": None}}))
    (tmp_path / "run_meta.json").write_text(json.dumps({"exit_code": "timeout"}))
    assert "timeout" in infra_failure(tmp_path)
    (tmp_path / "run_meta.json").write_text(json.dumps({"exit_code": 0}))
    assert infra_failure(tmp_path) is None
