"""Lesson 12 regression tests: the rendered CRD, operator install and sample equal the goldens.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

import k8slesson as kl
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("part", ["crd", "operator", "samples"])
def test_config_matches_golden(part):
    golden(__file__, f"{part}.yaml", kl.build(LESSON / "config" / part))
