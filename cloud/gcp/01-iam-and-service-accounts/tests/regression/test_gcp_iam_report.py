"""Regression: the first draft's findings and every scenario's decision under both drafts.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from gcpiam_lesson import load
from gcpiam_lesson.access import decide
from gcpiam_lesson.checks import check_policy, check_provider, check_service_accounts


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", {
        "policy": check_policy(load("policies", "first-draft")),
        "service_accounts": check_service_accounts(load("policies", "service-accounts")["first-draft"]),
        "provider": check_provider(load("wif", "first-draft-provider")),
    })


def test_decisions():
    lesson, draft = load("policies", "orders-prod"), load("policies", "first-draft")
    golden(__file__, "decisions.json", [
        {"scenario": s["name"], "lesson": decide(lesson, s), "first_draft": decide(draft, s)}
        for s in load("policies", "scenarios")["scenarios"]])
