"""Lesson 01 regression test: `kustomize build k8s` is byte-for-byte the reviewed golden file.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import k8slesson as kl
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def test_rendered_manifests_match_golden():
    golden(__file__, "k8s.yaml", kl.build(LESSON / "k8s"))
