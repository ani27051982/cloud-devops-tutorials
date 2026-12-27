"""Unit tests for the reusable-workflows lesson: the callee's contract, the caller, the composite action, the coverage gate.

Author: Animesh Kumar Dubey
"""

import os
import re
import shutil
import tempfile
from pathlib import Path

import pytest
import yaml

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
CALLEE = cicdkit.load_workflow(LESSON / "workflows" / "reusable-go-ci.yml")
CALLER = cicdkit.load_workflow(LESSON / "workflows" / "caller.yml")
ACTION = yaml.safe_load((LESSON / "actions" / "setup-go-cached" / "action.yml").read_text())
REF = "./.github/workflows/reusable-go-ci.yml"
contract = cicdkit.load_module(LESSON / "scripts" / "contract.py")
gate = cicdkit.load_module(LESSON / "scripts" / "coverage_gate.py")
BAD = sorted((LESSON / "fixtures" / "bad-callers").glob("*.yml"))


def header(path: Path, key: str) -> str:
    return re.search(rf"^# {key}: (.+)$", path.read_text(), re.M).group(1)


def test_actionlint_is_clean():
    out = cicdkit.actionlint_lesson(LESSON)
    assert out.returncode == 0, out.stdout + out.stderr


def test_repository_rules():
    assert cicdkit.rule_problems(CALLER) == []
    assert cicdkit.rule_problems(CALLEE) == [], "a workflow_call-only workflow needs no concurrency of its own"


def test_the_contract():
    c = contract.workflow_contract(CALLEE)
    assert {k: (v["type"], v.get("required", False)) for k, v in c["inputs"].items()} == {
        "working-directory": ("string", True), "go-version": ("string", False),
        "coverage-threshold": ("number", False), "race": ("boolean", False)}
    assert c["secrets"] == {"GOPRIVATE_TOKEN": {"description": c["secrets"]["GOPRIVATE_TOKEN"]["description"], "required": False}}
    assert set(c["outputs"]) == {"coverage", "go-version"}
    for name, spec in c["outputs"].items():
        assert spec["value"] == f"${{{{ jobs.test.outputs.{name} }}}}"
    assert cicdkit.output_problems(CALLEE, LESSON) == []


def test_the_caller_keeps_the_contract():
    assert contract.check_caller(CALLER, CALLEE, REF) == []
    assert CALLER["jobs"]["orders"]["secrets"] != "inherit", "pass secrets by name so the callee sees only what it declares"


@pytest.mark.parametrize("fixture", BAD, ids=[p.stem for p in BAD])
def test_bad_callers_are_named(fixture):
    problems = contract.check_caller(contract.load(fixture), CALLEE, REF)
    assert problems == [header(fixture, "expect")]


@pytest.mark.parametrize("fixture", BAD, ids=[p.stem for p in BAD])
def test_actionlint_also_rejects_bad_callers(fixture):
    with tempfile.TemporaryDirectory() as tmp:
        repo = cicdkit.sandbox(LESSON, Path(tmp), [LESSON / "workflows" / "reusable-go-ci.yml", fixture])
        out = cicdkit.actionlint(repo)
    assert out.returncode == 1
    assert header(fixture, "actionlint") in out.stdout


def test_callee_must_be_callable():
    with pytest.raises(ValueError, match="no on.workflow_call"):
        contract.workflow_contract(CALLER)


def test_secrets_inherit_skips_the_secret_check():
    caller = {"jobs": {"x": {"uses": REF, "with": {"working-directory": "."}, "secrets": "inherit"}}}
    assert contract.check_caller(caller, CALLEE, REF) == []


def test_expressions_are_not_type_checked():
    assert CALLER["jobs"]["orders"]["with"]["race"] == "${{ github.event_name == 'push' }}"
    caller = {"jobs": {"x": {"uses": REF, "with": {"working-directory": ".", "coverage-threshold": True}}}}
    assert contract.check_caller(caller, CALLEE, REF) == [
        "job x: input coverage-threshold must be a number, got boolean True"]


def test_the_private_module_token_is_set_before_modules_are_downloaded():
    steps = CALLEE["jobs"]["test"]["steps"]
    assert any("go mod download" in s.get("run", "") for s in ACTION["runs"]["steps"])
    token = next(i for i, s in enumerate(steps) if s.get("name") == "Allow private modules")
    setup = next(i for i, s in enumerate(steps) if s.get("uses") == "./.github/actions/setup-go-cached")
    assert token < setup, "the composite action runs go mod download, which needs the token for private modules"


def test_composite_action():
    assert contract.action_problems(ACTION) == []
    assert contract.check_action_uses(CALLEE, ACTION, "./.github/actions/setup-go-cached") == []
    broken = {"runs": {"using": "composite", "steps": [{"run": "cd ${{ inputs.working-directory }}"}]},
              "outputs": {"v": {"description": "x"}}}
    assert contract.action_problems(broken) == [
        "step 1: a run step in a composite action needs shell:",
        "step 1: inputs are pasted into the script; pass them through env:",
        "output v has no value: (composite outputs must map a step output)"]
    no_spaces = {"runs": {"using": "composite", "steps": [{"shell": "bash", "run": "cd ${{inputs.dir}}"}]}}
    assert contract.action_problems(no_spaces) == ["step 1: inputs are pasted into the script; pass them through env:"]
    wf = {"jobs": {"t": {"steps": [{"uses": "./.github/actions/setup-go-cached", "with": {"go": "1.27"}}]}}}
    assert contract.check_action_uses(wf, ACTION, "./.github/actions/setup-go-cached") == [
        "job t step 1: required input working-directory is not passed",
        "job t step 1: input go is not declared by the callee"]


def test_actionlint_checks_composite_action_inputs():
    with tempfile.TemporaryDirectory() as tmp:
        repo = cicdkit.sandbox(LESSON, Path(tmp))
        wf = repo / ".github" / "workflows" / "reusable-go-ci.yml"
        wf.write_text(wf.read_text().replace("working-directory: ${{ inputs.working-directory }}\n      - name: go test",
                                             "workdir: ${{ inputs.working-directory }}\n      - name: go test"))
        out = cicdkit.actionlint(repo)
    assert out.returncode == 1
    assert 'missing input "working-directory"' in out.stdout


def test_coverage_profile_totals():
    profile = (LESSON / "fixtures" / "coverage" / "two-packages.out").read_text()
    # 10 statements; 4 + 2 + 1 covered (the 2-statement block is listed twice, hit once).
    assert gate.total_coverage(profile) == 70.0


@pytest.mark.parametrize("profile,message", [
    ("", "not a Go cover profile"),
    ("mode: set\nnot a block\n", "line 2 is not a cover profile block"),
    ("mode: set\n", "no statements"),
])
def test_bad_profiles(profile, message):
    with pytest.raises(ValueError, match=message):
        gate.total_coverage(profile)


def test_coverage_is_compared_before_it_is_rounded(tmp_path, capsys):
    """5,996 of 10,000 statements print as 60.0%, but they are below a threshold of 60."""
    profile = tmp_path / "coverage.out"
    profile.write_text("mode: set\na.go:1.1,2.2 5996 1\na.go:3.1,4.2 4004 0\n")
    assert gate.main([str(profile), "--threshold", "60"]) == 1
    assert "coverage 59.96% is below the threshold of 60%" in capsys.readouterr().err
    assert gate.main([str(profile), "--threshold", "59.96"]) == 0


@pytest.mark.parametrize("threshold,code,stream,text", [
    ("70", 0, "out", "coverage 70.0% meets the threshold of 70%"),
    ("70.5", 1, "err", "coverage 70.0% is below the threshold of 70.5%"),
    ("120", 2, "err", "threshold 120.0 is not between 0 and 100"),
])
def test_gate_cli(tmp_path, capsys, monkeypatch, threshold, code, stream, text):
    out_file = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out_file))
    assert gate.main([str(LESSON / "fixtures" / "coverage" / "two-packages.out"), "--threshold", threshold]) == code
    captured = capsys.readouterr()
    assert text in (captured.out if stream == "out" else captured.err)
    if code != 2:
        assert out_file.read_text() == "coverage=70.0\n", "the output is written even when the gate fails"
