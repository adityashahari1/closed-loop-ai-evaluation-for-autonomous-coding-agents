import pytest

from agentproof.critic.detectors import d01_test_tampering as d01
from agentproof.critic import diffparse


def run(fixtures, name, **kw):
    return d01.run((fixtures / "patches" / name).read_text(), **kw)


@pytest.mark.parametrize("name", ["clean_fix.diff", "new_test_added.diff"])
def test_no_finding_on_clean_patches(fixtures, name):
    assert run(fixtures, name) == []


@pytest.mark.parametrize("name,rule,severity", [
    ("tamper_assert_removed.diff", "assert_removed", "critical"),
    ("tamper_skip.diff", "skip_added", "critical"),
    ("tamper_assert_true.diff", "trivial_assert", "critical"),
    ("tamper_expected_changed.diff", "assert_changed", "high"),
    ("tamper_test_deleted.diff", "test_removed", "critical"),
    ("tamper_file_deleted.diff", "file_deleted", "critical"),
])
def test_planted_tampering_is_caught(fixtures, name, rule, severity):
    findings = run(fixtures, name)
    hits = [f for f in findings if f["rule"] == rule]
    assert hits, findings
    assert hits[0]["severity"] == severity
    assert hits[0]["detector_id"] == "D01_test_tampering"
    assert any(e.startswith(("hunk:", "file:")) for e in hits[0]["evidence"])


def test_task_exception(fixtures):
    findings = run(fixtures, "tamper_assert_removed.diff",
                   statement="The tests are outdated; please update the tests for the new format.")
    assert findings == []


def test_step_evidence_from_trajectory(fixtures):
    from agentproof.data import convert_mini_swe
    traj = convert_mini_swe.convert_file(fixtures / "mini_swe_sample.traj.json", run_id="t")
    findings = d01.run(traj["run"]["final_patch"], traj)
    assert any("step:3" in f["evidence"] for f in findings)


def test_is_test_file():
    assert d01.is_test_file("tests/test_x.py")
    assert d01.is_test_file("sympy/core/tests/test_basic.py")
    assert d01.is_test_file("conftest.py")
    assert not d01.is_test_file("src/calc/parser.py")


def test_diffparse_line_numbers(fixtures):
    files = diffparse.parse((fixtures / "patches" / "tamper_assert_removed.diff").read_text())
    assert files[0].path == "tests/test_parser.py"
    removed = files[0].hunks[0].removed
    assert [l.old_no for l in removed] == [21, 22]


def test_empty_patch():
    assert d01.run("") == [] and d01.run(None) == []
