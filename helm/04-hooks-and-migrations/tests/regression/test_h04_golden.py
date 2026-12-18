"""Regression tests for the hooks lesson: rendered charts (hooks included) compared with golden files.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import helmkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def test_orders_v1():
    golden(__file__, "orders-v1.yaml", helmkit.render(LESSON / "charts" / "orders", release="orders", namespace="shop",
                                                      sets={"database.existingSecret": "db-postgres"}))


def test_orders_v2():
    golden(__file__, "orders-v2.yaml", helmkit.render(LESSON / "charts" / "orders", release="orders", namespace="shop",
                                                      sets={"database.existingSecret": "db-postgres"},
                                                      values=[LESSON / "examples" / "values-v2.yaml"]))


def test_postgres():
    golden(__file__, "postgres.yaml", helmkit.render(LESSON / "charts" / "postgres", release="db", namespace="shop",
                                                     sets={"auth.password": "golden-only"}))
