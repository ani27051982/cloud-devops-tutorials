"""Lesson 05 regression tests: rendered HPA, Deployment and load generator equal the goldens.

Author: Animesh Kumar Dubey

The metrics-server addon is a remote release manifest and is not rendered here
(that would need the network); the integration test installs it.
"""

from pathlib import Path

import k8slesson as kl
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def test_k8s_matches_golden():
    golden(__file__, "k8s.yaml", kl.build(LESSON / "k8s"))


def test_load_matches_golden():
    golden(__file__, "load.yaml", kl.build(LESSON / "load"))
