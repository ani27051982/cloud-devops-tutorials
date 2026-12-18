"""Regression: the index each query needs, and the first draft's findings.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from firestore_lesson import index_file, queries
from firestore_lesson.indexes import check, required


def test_required_indexes():
    golden(__file__, "required-indexes.json", {q["name"]: required(q) for q in queries()})


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", check(index_file("first-draft.indexes"), queries()))
