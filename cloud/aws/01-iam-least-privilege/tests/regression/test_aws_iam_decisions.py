"""Regression: the decision table for every scenario, and the linter's report on the bad policy.

Author: Animesh Kumar Dubey
"""

import json

from testkit import golden

from iam_policy import POLICIES, lint
from iam_policy.scenarios import table


def test_decision_table():
    golden(__file__, "decisions.json", table())


def test_lint_report_for_the_admin_policy():
    findings = lint(json.loads((POLICIES / "bad" / "orders-admin.json").read_text()))
    golden(__file__, "lint-orders-admin.json", [list(f) for f in findings])
