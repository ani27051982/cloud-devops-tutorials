"""Lesson 04 regression tests: rendered QoS Deployments and the memory hog equal the goldens.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import k8slesson as kl
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def test_k8s_matches_golden():
    golden(__file__, "k8s.yaml", kl.build(LESSON / "k8s"))


def test_oom_matches_golden():
    golden(__file__, "oom.yaml", kl.build(LESSON / "oom"))
