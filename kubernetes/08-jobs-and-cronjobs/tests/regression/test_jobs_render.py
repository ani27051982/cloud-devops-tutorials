"""Lesson 08 regression tests: rendered orders, CronJob and Jobs equal the goldens.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import k8slesson as kl
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def test_k8s_matches_golden():
    golden(__file__, "k8s.yaml", kl.build(LESSON / "k8s"))


def test_jobs_match_golden():
    golden(__file__, "jobs.yaml", kl.build(LESSON / "jobs"))
