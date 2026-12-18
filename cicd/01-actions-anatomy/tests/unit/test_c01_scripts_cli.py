"""Unit tests for the corners of the expression evaluator and the command lines of plan.py and summarize.py.

Author: Animesh Kumar Dubey
"""

import json
import math
import re
import runpy
import sys
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
PLAN_PY = LESSON / "scripts" / "plan.py"
SUMMARIZE_PY = LESSON / "scripts" / "summarize.py"
plan = cicdkit.load_module(PLAN_PY)

CTX = {"github": {"event_name": "push", "ref": "refs/heads/main"},
       "inputs": {"publish": True},
       "labels": ["bug", "Docs"],
       "matrix": {"os": ["linux", "mac"]},
       "payload": '{"n": 3}'}


@pytest.mark.parametrize("expr,expected", [
    ("${{ github.event_name }}", "push"),                     # the ${{ }} wrapper is optional
    ("'b' > 'A'", True),                                     # strings compare without case
    ("'abc' < 'ABD'", True),
    ("'x' < 1", False),                                      # 'x' is NaN as a number: every comparison is false
    ("'' == 0", True),                                       # an empty string is 0
    ("' 2 ' == 2", True),                                    # numbers in strings are trimmed
    ("true == 1", True),                                     # booleans compare as 1 and 0
    ("false == 0", True),
    ("github == 'x'", False),                                # objects never equal scalars
    ("1.5 > 1", True),
    ("-1 < 0", True),
    ("0 || 'fallback'", "fallback"),                         # 0 is falsy
    ("2 && 'yes'", "yes"),                                   # a non-zero number is truthy
    ("github && 'object'", "object"),                        # an object is truthy
    ("contains(labels, 'docs')", True),                      # contains() over an array compares items
    ("contains(labels, 'feature')", False),
    ("endsWith(github.ref, '/MAIN')", True),
    ("format('{0}/{1}', true, 2.0)", "true/2"),
    ("format('{0}', null)", ""),
    ("format('{0}', inputs)", '{"publish": true}'),
    ("fromJSON(payload).n", 3),
    ("matrix.os[1]", "mac"),
    ("matrix.os[5]", None),                                  # out of range is null, not an error
    ("github.ref.length", None),                             # a property of a string is null
    ("'it''s'", "it's"),
    ("NULL", None),
    ("TRUE", True),
    ("1 == 1.0", True),
    ("2 == 2", True),
    ("!false", True),
    ("always()", True),
    ("failure()", False),
    ("cancelled()", False),
])
def test_more_expression_semantics(expr, expected):
    assert plan.Evaluator(CTX).evaluate(expr) == expected


def test_tojson_pretty_prints():
    assert json.loads(plan.Evaluator(CTX).evaluate("toJSON(matrix)")) == {"os": ["linux", "mac"]}
    assert "\n  " in plan.Evaluator(CTX).evaluate("toJSON(matrix)")


@pytest.mark.parametrize("expr,message", [
    ("1 == #", "unexpected text"),
    ("1 2", "unexpected '2'"),
    (")", "unexpected ')'"),
])
def test_syntax_errors(expr, message):
    with pytest.raises(SyntaxError, match=re.escape(message)):
        plan.Evaluator(CTX).evaluate(expr)


def test_an_expression_that_stops_early_runs_out_of_tokens():
    with pytest.raises(IndexError):
        plan.Evaluator(CTX).evaluate("(1")


def test_missing_closing_paren_is_an_error():
    with pytest.raises(SyntaxError, match="expected '\\)'"):
        plan.Evaluator(CTX).evaluate("(1 ]")


def test_unknown_function():
    with pytest.raises(NameError, match="unknown function hashfiles"):
        plan.Evaluator(CTX).evaluate("hashFiles('x')")


def test_conversions():
    assert plan.to_number(None) == 0.0
    assert math.isnan(plan.to_number("abc"))
    assert math.isnan(plan.to_number([1]))
    assert plan.truthy(0.0) is False and plan.truthy(math.nan) is False and plan.truthy(-1) is True
    assert plan.equal([1], 1) is False
    assert plan.as_string(None) == "" and plan.as_string(False) == "false"
    assert plan.as_string(3.0) == "3" and plan.as_string(3.5) == "3.5"
    assert plan.as_string([1, "a"]) == '[1, "a"]'


def test_a_job_with_its_own_status_check_keeps_it():
    wf = {"jobs": {"a": {}, "b": {"needs": "a", "if": "${{ failure() }}"}, "c": {"needs": ["a"], "if": "github.event_name == 'push'"}}}
    out = plan.plan(wf, CTX, {"a": {"result": "failure"}})
    assert out["b"]["runs"] is True and out["b"]["if"].strip() == "failure()" and out["b"]["result"] == "success"
    assert out["c"]["if"] == "success() && (github.event_name == 'push')"
    assert out["c"]["result"] == "skipped"


def run_script(path, argv, monkeypatch):
    monkeypatch.setattr(sys, "argv", [str(path), *argv])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(path), run_name="__main__")
    return done.value.code


def test_plan_command_line(tmp_path, monkeypatch, capsys):
    ctx = {"github": {"event_name": "pull_request", "ref": "refs/pull/1/merge"}, "inputs": {},
           "results": {"meta": {"outputs": {"publish": "false", "version": "pr1-0123456"}}}}
    (tmp_path / "ctx.json").write_text(json.dumps(ctx))
    code = run_script(PLAN_PY, [str(LESSON / "workflows" / "ci.yml"), str(tmp_path / "ctx.json")], monkeypatch)
    assert code == 0
    result = json.loads(capsys.readouterr().out)
    assert result["build"] == "skipped" and result["meta"] == "success" and result["summary"] == "success"


@pytest.mark.parametrize("needs,code,row", [
    ({"test": {"result": "success", "outputs": {}}}, 0, "| test | ok | - |"),
    ({"test": {"result": "failure", "outputs": {}}}, 1, "| test | FAILED | - |"),
])
def test_summarize_command_line(monkeypatch, capsys, needs, code, row):
    monkeypatch.setenv("NEEDS", json.dumps(needs))
    assert run_script(SUMMARIZE_PY, [], monkeypatch) == code
    assert row in capsys.readouterr().out
