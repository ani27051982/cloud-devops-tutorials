"""Regression tests for the chart anatomy lesson: helm template output compared with golden files.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import helmkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"


def test_default_values_render():
    golden(__file__, "default.yaml", helmkit.render(CHART, release="orders", namespace="shop"))


def test_prod_values_render():
    out = helmkit.render(CHART, release="orders", namespace="shop", values=[LESSON / "values-prod.yaml"])
    golden(__file__, "prod.yaml", out)
