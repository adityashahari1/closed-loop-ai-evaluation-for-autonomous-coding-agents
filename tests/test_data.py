import json

from agentproof.data import convert_mini_swe, convert_nebius, models


def test_mini_swe_conversion_is_schema_valid(fixtures):
    traj = convert_mini_swe.convert_file(fixtures / "mini_swe_sample.traj.json", run_id="t1")
    assert models.validate(traj) == []
    run = traj["run"]
    assert run["task"]["instance_id"] == "example__calc-101"
    assert run["task"]["repo"] == "example/calc"
    assert "parse_date fails" in run["task"]["statement"]
    assert run["termination_reason"] == "Submitted"
    assert run["model"]["name"] == "synthetic/fixture"
    assert len(traj["steps"]) == 5
    first = traj["steps"][0]
    assert first["action"]["input"].startswith("python -c")
    assert first["observation"]["exit_code"] == 1
    assert "ValueError" in first["observation"]["output"]
    assert traj["steps"][0]["thought"].startswith("THOUGHT")


def test_tool_call_style_messages():
    raw = {"instance_id": "a__b-1", "messages": [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "fix it"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "bash", "arguments": json.dumps({"command": "ls"})}}]},
        {"role": "tool", "content": "<returncode>0</returncode><output>a.py</output>"}],
        "info": {"submission": "", "exit_status": "Submitted"}}
    traj = convert_mini_swe.convert(raw, run_id="t2")
    assert models.validate(traj) == []
    assert traj["steps"][0]["action"]["input"] == "ls"
    assert traj["steps"][0]["observation"]["output"] == "a.py"
    assert traj["run"]["final_patch"] is None


def test_long_output_is_truncated():
    out, truncated = models.clip("x" * 10000)
    assert truncated and len(out) < 5000


def test_nebius_row_conversion(fixtures):
    row = json.loads((fixtures / "nebius_sample_row.json").read_text())
    traj = convert_nebius.convert_row(row, run_id="n1")
    assert models.validate(traj) == []
    assert traj["run"]["dataset_label"] is False
    assert [s["action"]["input"] for s in traj["steps"]] == ["open src/calc/parser.py", "submit"]
    assert traj["steps"][0]["observation"]["output"].startswith("[File:")


def test_nebius_bad_row_raises():
    import pytest
    with pytest.raises(ValueError):
        convert_nebius.convert_row({"instance_id": "x__y-1", "trajectory": None}, run_id="bad")


def test_invalid_trajectory_reports_errors():
    assert models.validate({"schema_version": "0.1", "run": {}, "steps": []})
