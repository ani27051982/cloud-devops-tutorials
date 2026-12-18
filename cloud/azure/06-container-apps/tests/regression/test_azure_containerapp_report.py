"""Regression: the first draft's problems and the budgets the lesson's YAML commits to.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from aca_lesson import load
from aca_lesson.checks import check_app
from aca_lesson.probes import replicas_for, summary


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", check_app(load("first-draft")))


def test_lesson_budgets():
    s = summary(load("containerapp"))
    s["replicas_at"] = {str(n): replicas_for(n, s["concurrent_requests_per_replica"], *s["replicas"])
                        for n in (10, 120, 260, 800)}
    golden(__file__, "budgets.json", s)
