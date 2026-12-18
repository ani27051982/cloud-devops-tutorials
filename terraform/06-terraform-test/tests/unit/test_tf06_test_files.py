"""Lesson 06 unit tests: the module follows the rules and its .tftest.hcl files cover every rule it has.

Author: Animesh Kumar Dubey

`terraform test` itself needs the aws provider's schema (init), so it runs in the integration
level; here the test files are parsed and checked for coverage, offline.
"""

from pathlib import Path

import hclrules

LESSON = Path(__file__).resolve().parents[2]
MODULE = LESSON / "modules/artifact-bucket"
TEST_FILES = sorted((MODULE / "tests").glob("*.tftest.hcl"))


def _runs(f: Path) -> dict:
    return dict(hclrules.labelled(hclrules.load(f).get("run", [])))


def test_terraform_fmt_is_clean_including_tftest_files():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_three_test_files_and_every_run_asserts_or_expects_a_failure():
    assert [f.name for f in TEST_FILES] == ["overrides.tftest.hcl", "unit.tftest.hcl", "validation.tftest.hcl"]
    for f in TEST_FILES:
        for name, run in _runs(f).items():
            assert run.get("assert") or run.get("expect_failures"), f"{f.name}: run {name} checks nothing"


def test_every_test_file_mocks_aws_and_configures_no_real_provider():
    for f in TEST_FILES:
        cfg = hclrules.load(f)
        assert any("aws" in m for m in cfg.get("mock_provider", [])), f.name
        assert "provider" not in cfg, f"{f.name} must not talk to a real endpoint"


def test_every_validated_variable_and_the_precondition_have_an_expect_failures_run():
    expected = set()
    for name, var in hclrules.labelled(hclrules.merged(MODULE)["variable"]):
        if var.get("validation"):
            expected.add(f"var.{name}")
    for rtype, rname, body in hclrules.resources(hclrules.merged(MODULE)):
        if any("precondition" in lc for lc in body.get("lifecycle", [])):
            expected.add(f"{rtype}.{rname}")
    covered = {target for f in TEST_FILES for run in _runs(f).values() for target in run.get("expect_failures", [])}
    assert expected == {"var.name", "var.environment", "var.tags", "aws_s3_bucket.this"}
    assert expected <= covered, f"not covered: {expected - covered}"


def test_mocked_values_match_what_moto_returns():
    """The mocked account id is Moto's default, so the example's real apply can be compared."""
    text = (MODULE / "tests/unit.tftest.hcl").read_text()
    assert 'account_id = "123456789012"' in text
    assert 'arn = "arn:aws:s3:::orders-artifacts-dev"' in text
