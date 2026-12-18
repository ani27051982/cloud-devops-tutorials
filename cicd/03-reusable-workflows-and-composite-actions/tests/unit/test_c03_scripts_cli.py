"""Unit tests for the command lines of contract.py and coverage_gate.py, and the corners they handle.

Author: Animesh Kumar Dubey
"""

import runpy
import sys
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
CONTRACT_PY = LESSON / "scripts" / "contract.py"
GATE_PY = LESSON / "scripts" / "coverage_gate.py"
contract = cicdkit.load_module(CONTRACT_PY)
gate = cicdkit.load_module(GATE_PY)
PROFILE = LESSON / "fixtures" / "coverage" / "two-packages.out"


def run_main(path, argv, monkeypatch):
    monkeypatch.setattr(sys, "argv", [str(path), *map(str, argv)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(path), run_name="__main__")
    return done.value.code


def test_contract_cli_passes_the_lesson_caller(monkeypatch, capsys):
    code = run_main(CONTRACT_PY, [LESSON / "workflows" / "caller.yml", LESSON / "workflows" / "reusable-go-ci.yml"],
                    monkeypatch)
    assert code == 0
    assert capsys.readouterr().out == ""


def test_contract_cli_prints_each_problem(monkeypatch, capsys):
    bad = LESSON / "fixtures" / "bad-callers" / "unknown-input.yml"
    code = run_main(CONTRACT_PY, [bad, LESSON / "workflows" / "reusable-go-ci.yml"], monkeypatch)
    assert code == 1
    assert "is not declared by the callee" in capsys.readouterr().out


def test_contract_cli_takes_the_ref_the_caller_uses(tmp_path, monkeypatch, capsys):
    caller = tmp_path / "caller.yml"
    caller.write_text("on: push\njobs:\n  ci:\n    uses: org/repo/.github/workflows/go.yml@v1\n    with:\n      nope: 1\n")
    callee = LESSON / "workflows" / "reusable-go-ci.yml"
    assert run_main(CONTRACT_PY, [caller, callee], monkeypatch) == 0           # the default ref matches no job
    assert run_main(CONTRACT_PY, [caller, callee, "org/repo/.github/workflows/go.yml@v1"], monkeypatch) == 1
    assert "job ci: input nope is not declared by the callee" in capsys.readouterr().out


def test_an_action_that_is_not_composite():
    assert contract.action_problems({"runs": {"using": "node24", "main": "index.js"}}) == ["runs.using must be composite"]
    assert contract.action_problems({}) == ["runs.using must be composite"]


def test_gate_skips_blank_lines():
    assert gate.total_coverage("mode: count\n\npkg/a.go:1.1,2.2 3 1\n\npkg/a.go:3.1,4.2 1 0\n") == 75.0


def test_gate_reports_a_missing_profile(tmp_path, capsys):
    assert gate.main([str(tmp_path / "nope.out"), "--threshold", "80"]) == 2
    assert "coverage gate: [Errno 2]" in capsys.readouterr().err


def test_gate_reports_a_profile_that_is_not_one(tmp_path, capsys):
    bad = tmp_path / "bad.out"
    bad.write_text("hello\n")
    assert gate.main([str(bad), "--threshold", "80"]) == 2
    assert "coverage gate: not a Go cover profile" in capsys.readouterr().err


def test_gate_cli_without_github_output(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert run_main(GATE_PY, [PROFILE, "--threshold", "60"], monkeypatch) == 0
    assert capsys.readouterr().out == "coverage 70.0% meets the threshold of 60%\n"
