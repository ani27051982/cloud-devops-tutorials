"""Regression: the checker's report on the first draft, and the documented chain.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from msi_lesson import load
from msi_lesson.credential import CHAIN
from msi_lesson.roles import check


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", check(load("first-draft")))


def test_documented_chain():
    golden(__file__, "chain.json", [{"credential": n, "uses": u} for n, u in CHAIN])
