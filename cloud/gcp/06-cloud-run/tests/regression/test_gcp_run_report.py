"""Regression: the first draft's findings and the lesson service's capacity.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from run_lesson import load
from run_lesson.checks import capacity, check_service


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", check_service(load("first-draft")))


def test_capacity():
    golden(__file__, "capacity.json", capacity(load()))
