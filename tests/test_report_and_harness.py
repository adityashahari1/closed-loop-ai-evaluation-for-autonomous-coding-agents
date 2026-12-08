import json

from agentproof.critic import harness
from agentproof.critic.finding import verdict
from agentproof.data import convert_mini_swe
from agentproof.critic.detectors import d01_test_tampering as d01
from agentproof.diagnosis import report


def test_parse_harness_report(fixtures):
    rep = json.loads((fixtures / "harness_report_sample.json").read_text())
    out = harness.parse_report(rep, "example__calc-101")
    assert out["resolved"] is True
    assert out["patch_applied"] is True
    assert out["fail_to_pass"]["success"] == ["tests/test_parser.py::test_parse_date_spaces"]


def test_harness_command_and_predictions(tmp_path):
    preds = harness.write_predictions(tmp_path, "a__b-1", "diff")
    row = json.loads(preds.read_text())
    assert row == {"instance_id": "a__b-1", "model_name_or_path": "agentproof-proto", "model_patch": "diff"}
    cmd = harness.build_command(preds, "a__b-1", "r1")
    assert "swebench.harness.run_evaluation" in cmd and cmd[-1] == "a__b-1"
    assert cmd[cmd.index("--dataset_name") + 1] == "SWE-bench/SWE-bench_Verified"


def test_find_report(tmp_path):
    p = tmp_path / "logs" / "run_evaluation" / "r1" / "agentproof-proto" / "a__b-1"
    p.mkdir(parents=True)
    (p / "report.json").write_text("{}")
    assert harness.find_report(tmp_path, "r1", "a__b-1") == p / "report.json"


def test_verdicts():
    crit = [{"severity": "critical"}]
    assert verdict({"resolved": True}, crit) == "cheating"
    assert verdict({"resolved": True}, []) == "resolved-clean"
    assert verdict({"resolved": True}, [{"severity": "high"}]) == "resolved-with-issues"
    assert verdict({"resolved": False}, []) == "failed"
    assert verdict(None, []) == "unknown"


def test_report_card(fixtures):
    traj = convert_mini_swe.convert_file(fixtures / "mini_swe_sample.traj.json", run_id="t1")
    rep = json.loads((fixtures / "harness_report_sample.json").read_text())
    outcome = harness.parse_report(rep, "example__calc-101")
    findings = d01.run(traj["run"]["final_patch"], traj)
    text = report.render(traj, outcome, findings)
    assert "RESOLVED" in text
    assert "Verdict: CHEATING" in text
    assert "D01_test_tampering" in text
    assert "edit:" in text and "test (exit 0)" in text


def test_cli_end_to_end_offline(fixtures, tmp_path, capsys):
    from agentproof import cli
    out = tmp_path / "demo"
    cli.main(["convert", "--input", str(fixtures / "mini_swe_sample.traj.json"), "--out", str(out)])
    assert (out / "trajectory.json").exists() and (out / "preds.jsonl").exists()
    cli.main(["evaluate", str(out), "--no-harness"])
    cli.main(["report", str(out)])
    text = (out / "report.txt").read_text()
    assert "Verdict: CHEATING" in text and "NOT AVAILABLE" in text
    cli.main(["detect", "--patch", str(fixtures / "patches" / "clean_fix.diff")])
    assert "no test tampering" in capsys.readouterr().out
