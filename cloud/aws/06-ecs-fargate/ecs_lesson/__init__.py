"""ECS on Fargate for the orders service: task definition, service and their checks.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import json
from pathlib import Path

LESSON = Path(__file__).resolve().parent.parent


def load(name: str) -> dict:
    """``load("orders")`` reads ``taskdef/orders.json``."""
    return json.loads((LESSON / "taskdef" / f"{name}.json").read_text(encoding="utf-8"))
