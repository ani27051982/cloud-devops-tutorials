"""Lesson 02 regression test: the rendered manifests, hashes included, equal the goldens.

Author: Animesh Kumar Dubey

The hash suffixes are a pure function of the content, so a changed golden name
is the signal that a configuration value changed.
"""

from pathlib import Path

import k8slesson as kl
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def test_k8s_matches_golden():
    golden(__file__, "k8s.yaml", kl.build(LESSON / "k8s"))


def test_broken_matches_golden():
    golden(__file__, "broken.yaml", kl.build(LESSON / "broken"))
