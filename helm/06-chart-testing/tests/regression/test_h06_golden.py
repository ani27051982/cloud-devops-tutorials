"""Regression tests for the chart-testing lesson: the render (with the test hook) and the inventory of unit tests.

Author: Animesh Kumar Dubey

The inventory golden makes deleting a unit test a visible change in review.
"""

from pathlib import Path

import yaml

import helmkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "charts" / "orders"


def test_render_with_test_hook():
    golden(__file__, "orders.yaml", helmkit.render(CHART, release="orders", namespace="shop"))


def test_unit_test_inventory():
    inventory = {}
    for suite in sorted((CHART / "tests").glob("*_test.yaml")):
        doc = yaml.safe_load(suite.read_text())
        inventory[doc["suite"]] = {"templates": doc["templates"], "tests": [t["it"] for t in doc["tests"]]}
    golden(__file__, "unittest-inventory.json", inventory)
