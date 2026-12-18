"""Regression tests for the templates-and-helpers lesson: one golden render per values file.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

import helmkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"
CASES = {"default": [], "dev": [LESSON / "examples" / "values-dev.yaml"],
         "prod": [LESSON / "examples" / "values-prod.yaml"]}


@pytest.mark.parametrize("name", sorted(CASES))
def test_render(name):
    golden(__file__, f"{name}.yaml", helmkit.render(CHART, release="shop", namespace="prod", values=CASES[name]))
