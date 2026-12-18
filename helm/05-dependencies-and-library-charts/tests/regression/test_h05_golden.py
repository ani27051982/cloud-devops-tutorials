"""Regression tests for the dependencies lesson: the umbrella rendered with each switch combination.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

import helmkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
CASES = {
    "default": {},
    "worker-off": {"orders-worker.enabled": "false"},
    "backend-off-api-on": {"tags.backend": "false", "orders-api.enabled": "true"},
}


@pytest.fixture(scope="module")
def platform(tmp_path_factory) -> Path:
    root = helmkit.build_tree(LESSON / "charts", tmp_path_factory.mktemp("h05g"), ["orders-api", "orders-worker", "platform"])
    return root / "platform"


@pytest.mark.parametrize("name", sorted(CASES))
def test_render(platform, name):
    golden(__file__, f"{name}.yaml", helmkit.render(platform, release="shop", namespace="prod", sets=CASES[name]))
