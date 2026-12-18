"""lintkit with stand-in tflint and docker: how each linter is called and how its JSON becomes plain data.

Author: Animesh Kumar Dubey

Lesson 07's own tests run the real tflint, Checkov and conftest on the lesson's
good and bad configurations; these tests pin down the parsing and the command
lines with fixed reports, so they also run where the tools are not installed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import lintkit
import tfkit

TFLINT_HCL = '''config {
  call_module_type = "none"
}

plugin "aws" {
  enabled = true
  version = "0.39.0"
}

rule "terraform_naming_convention" {
  enabled = true
}
'''


@pytest.fixture
def lesson(tmp_path):
    root = tmp_path / "07"
    (root / "bad").mkdir(parents=True)
    (root / ".tflint.hcl").write_text(TFLINT_HCL)
    (root / ".checkov.yaml").write_text("check:\n  - CKV_AWS_20\n")
    return root


def issue(rule: str, file: str, line: int) -> dict:
    return {"rule": {"name": rule}, "range": {"filename": file, "start": {"line": line}}}


def test_tflint_offline_drops_the_aws_plugin_and_sorts_the_issues(tools, lesson, tmp_path):
    tools.answer("tflint---chdir=" + str(lesson / "bad"), json.dumps({"issues": [
        issue("terraform_typed_variables", "bad/variables.tf", 9),
        issue("terraform_documented_outputs", "bad/outputs.tf", 2),
        issue("terraform_documented_outputs", "bad/outputs.tf", 1)], "errors": []}), rc=2)
    found = lintkit.tflint(lesson / "bad", tmp_path, aws=False)
    assert found == [("terraform_documented_outputs", "outputs.tf", 1), ("terraform_documented_outputs", "outputs.tf", 2),
                     ("terraform_typed_variables", "variables.tf", 9)]
    (call,) = tools.calls()
    offline = tmp_path / "tflint-offline.hcl"
    assert call["args"] == [f"--chdir={lesson / 'bad'}", f"--config={offline}", "--format=json"]
    assert 'plugin "aws"' not in offline.read_text() and 'rule "terraform_naming_convention"' in offline.read_text()
    assert "TFLINT_PLUGIN_DIR" not in call["env"]


def test_tflint_with_the_aws_plugin_uses_the_lesson_config_and_plugin_dir(tools, lesson, tmp_path, monkeypatch):
    monkeypatch.delenv("TFLINT_PLUGIN_DIR", raising=False)
    tools.answer("tflint---chdir=" + str(lesson / "bad"), json.dumps({"issues": [], "errors": []}))
    assert lintkit.tflint(lesson / "bad", tmp_path, aws=True, plugin_dir=tmp_path / "plugins") == []
    (call,) = tools.calls()
    assert call["args"][1] == f"--config={lesson / '.tflint.hcl'}"
    assert not (tmp_path / "tflint-offline.hcl").exists()


def test_tflint_errors_fail_the_test(tools, lesson, tmp_path):
    tools.answer("tflint---chdir=" + str(lesson / "bad"),
                 json.dumps({"issues": [], "errors": [{"message": "Failed to load configurations"}]}), rc=1)
    with pytest.raises(AssertionError, match="Failed to load configurations"):
        lintkit.tflint(lesson / "bad", tmp_path, aws=False)


def checkov_report(passed: list[tuple[str, str]], failed: list[tuple[str, str]]) -> dict:
    return {"check_type": "terraform", "results": {
        "passed_checks": [{"check_id": c, "resource": r} for c, r in passed],
        "failed_checks": [{"check_id": c, "resource": r} for c, r in failed]}}


def test_checkov_dir_reads_one_report_or_a_list_of_them(tools, lesson):
    tools.answer("docker-run---rm", json.dumps(checkov_report([("CKV_AWS_20", "aws_s3_bucket.a")],
                                                             [("CKV_AWS_21", "aws_s3_bucket.a")])), rc=1)
    assert lintkit.checkov_dir(lesson, "bad") == {"passed": {("CKV_AWS_20", "aws_s3_bucket.a")},
                                                  "failed": {("CKV_AWS_21", "aws_s3_bucket.a")}}
    tools.answer("docker-run---rm", json.dumps([checkov_report([], []), {"check_type": "secrets"}]))
    assert lintkit.checkov_dir(lesson, "good") == {"passed": set(), "failed": set()}
    assert tools.argv()[0] == ["docker", "run", "--rm", "-v", f"{lesson}:/src:ro", "-w", "/src", tfkit.CHECKOV_IMAGE,
                               "--config-file", ".checkov.yaml", "-d", "bad", "--framework", "terraform",
                               "-o", "json"]


def test_checkov_crashing_fails_the_test(tools, lesson):
    tools.answer("docker-run---rm", "", rc=2, err="Traceback: parsing failed\n")
    with pytest.raises(AssertionError, match="Traceback: parsing failed"):
        lintkit.checkov_dir(lesson, "bad")


def test_checkov_plan_copies_the_check_list_next_to_the_plan(tools, lesson, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    tools.answer("docker-run---rm", json.dumps(checkov_report([], [("CKV_AWS_20", "aws_s3_bucket.b")])), rc=1)
    assert lintkit.checkov_plan(lesson, work, "bad-plan.json")["failed"] == {("CKV_AWS_20", "aws_s3_bucket.b")}
    assert (work / ".checkov.yaml").read_text() == (lesson / ".checkov.yaml").read_text()
    assert tools.argv()[0][-8:] == ["--config-file", ".checkov.yaml", "-f", "bad-plan.json",
                                    "--framework", "terraform_plan", "-o", "json"]
    assert tools.argv()[0][4] == f"{work}:/src:ro"


def test_conftest_verify_and_test(tools, lesson):
    tools.answer("docker-run---rm", "4 tests, 4 passed\n")
    assert lintkit.conftest(lesson, ["verify", "--policy", "policy"]).stdout == "4 tests, 4 passed\n"
    lintkit.conftest(lesson, ["test", "plan.json"])
    verify, test = tools.argv()
    assert verify[-4:] == ["verify", "--policy", "policy", "--no-color"] and verify[-5] == tfkit.CONFTEST_IMAGE
    assert test[-2:] == ["test", "plan.json"]


def test_conftest_failures_groups_deny_messages_by_file(tools, lesson):
    tools.answer("docker-run---rm", json.dumps([
        {"filename": "bad-plan.json", "failures": [{"msg": "z: bucket is public"}, {"msg": "a: no tags"}]},
        {"filename": "good-plan.json", "failures": None},
        {"filename": "empty.json"}]), rc=1)
    assert lintkit.conftest_failures(lesson, "policy", ["bad-plan.json", "good-plan.json", "empty.json"]) == {
        "bad-plan.json": ["a: no tags", "z: bucket is public"], "good-plan.json": [], "empty.json": []}
    assert tools.argv()[0][-9:] == ["test", "--no-color", "--policy", "policy", "-o", "json",
                                    "bad-plan.json", "good-plan.json", "empty.json"]
    tools.answer("docker-run---rm", "", rc=2, err="rego_parse_error\n")
    with pytest.raises(AssertionError, match="rego_parse_error"):
        lintkit.conftest_failures(lesson, "policy", ["x.json"])


def test_the_lessons_own_config_has_an_aws_block_to_strip():
    text = (Path(tfkit.SECTION) / "07-policy-and-linting" / ".tflint.hcl").read_text()
    assert 'plugin "aws" {' in text
