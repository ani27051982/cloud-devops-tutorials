"""Lesson 07 unit tests: tflint, Checkov and conftest each pass good/ and catch what they should in bad/.

Author: Animesh Kumar Dubey

Offline: tflint's bundled terraform ruleset, the pinned Checkov and conftest images (Docker),
python-hcl2. The aws ruleset is a tflint plugin downloaded by `tflint --init` from GitHub; that
test skips on a laptop without access and fails in CI if it cannot install.
"""

import re
from pathlib import Path

import pytest
from testkit import IN_CI, need, sh

import hclrules
import lintkit

LESSON = Path(__file__).resolve().parents[2]

BAD_TFLINT = {"terraform_documented_variables", "terraform_naming_convention", "terraform_required_version",
              "terraform_typed_variables", "terraform_unused_declarations"}
BAD_CHECKOV = {"CKV2_AWS_6", "CKV_AWS_20", "CKV_AWS_21", "CKV_AWS_23", "CKV_AWS_24", "CKV_AWS_79", "CKV_AWS_8"}


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules_except_the_deliberately_bad_folder():
    hclrules.assert_lesson_rules(LESSON, deliberately_bad=("bad",))


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_the_bad_folder_breaks_the_section_rules():
    assert hclrules.violations(LESSON / "bad"), "bad/ must violate the rules the rest of the section follows"


def test_tflint_terraform_rules(tmp_path):
    assert lintkit.tflint(LESSON / "good", tmp_path, aws=False) == []
    assert {rule for rule, _, _ in lintkit.tflint(LESSON / "bad", tmp_path, aws=False)} == BAD_TFLINT


def test_tflint_aws_ruleset_finds_the_invalid_instance_type(tmp_path):
    need("tflint")
    home = tmp_path / "home"
    init = sh(["tflint", "--init", f"--config={LESSON / '.tflint.hcl'}"], check=False, timeout=300,
              env={"TFLINT_PLUGIN_DIR": str(home)})
    if init.returncode != 0:
        if IN_CI:
            pytest.fail(f"tflint --init failed:\n{init.stdout}{init.stderr}")
        pytest.skip("tflint --init cannot download the aws ruleset here (GitHub)")
    line = next(i for i, text in enumerate((LESSON / "bad/main.tf").read_text().splitlines(), 1)
                if "t2.superlarge" in text)
    issues = lintkit.tflint(LESSON / "bad", tmp_path, aws=True, plugin_dir=home)
    assert ("aws_instance_invalid_type", "main.tf", line) in issues
    assert lintkit.tflint(LESSON / "good", tmp_path, aws=True, plugin_dir=home) == []


def test_checkov_passes_good_and_fails_bad_on_exactly_the_chosen_checks():
    good = lintkit.checkov_dir(LESSON, "good")
    assert good["failed"] == set() and len(good["passed"]) == 7
    bad = lintkit.checkov_dir(LESSON, "bad")
    assert {check for check, _ in bad["failed"]} == BAD_CHECKOV and bad["passed"] == set()


def test_conftest_policies_have_passing_unit_tests():
    p = lintkit.conftest(LESSON, ["verify", "--policy", "policy"])
    assert p.returncode == 0, p.stdout + p.stderr
    assert re.search(r"11 tests, 11 passed, 0 warnings, 0 failures", p.stdout)


def test_checkov_config_lists_only_the_checks_the_lesson_teaches():
    text = (LESSON / ".checkov.yaml").read_text()
    assert set(re.findall(r"^\s*-\s*(CKV2?_AWS_\d+)", text, re.M)) == BAD_CHECKOV


def test_tflint_aws_plugin_is_pinned():
    text = (LESSON / ".tflint.hcl").read_text()
    assert re.search(r'plugin "aws" \{[^}]*version = "\d+\.\d+\.\d+"', text, re.S)
