"""Lesson 07 regression: what each tool reports, as golden files (offline: tflint, Docker images).

Author: Animesh Kumar Dubey

A new Checkov or conftest release that changes a message, or a rule that stops firing, shows up
as a reviewable diff instead of a silent pass.
"""

from pathlib import Path

import hclrules
import lintkit
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


def test_conftest_findings_on_the_plan_fixtures_match_golden():
    files = [f"policy/testdata/{n}" for n in ("bad-plan.json", "good-plan.json", "replace-bucket-plan.json")]
    tfkit.golden_json(__file__, "conftest-fixtures.json", lintkit.conftest_failures(LESSON, "policy", files))


def test_checkov_findings_on_bad_match_golden():
    bad = lintkit.checkov_dir(LESSON, "bad")
    tfkit.golden_json(__file__, "checkov-bad.json", sorted(f"{check} {res}" for check, res in bad["failed"]))


def test_tflint_offline_findings_on_bad_match_golden(tmp_path):
    issues = lintkit.tflint(LESSON / "bad", tmp_path, aws=False)
    tfkit.golden_json(__file__, "tflint-bad.json", [f"{rule} {f}:{line}" for rule, f, line in issues])
