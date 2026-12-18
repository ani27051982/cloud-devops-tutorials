"""IAM least privilege: a policy evaluator, a linter and the orders service's policies.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import json
from pathlib import Path

from .evaluator import Decision, Policy, Request, evaluate
from .lint import lint

POLICIES = Path(__file__).resolve().parent.parent / "policies"


def load(name: str) -> Policy:
    """``load("orders-service")`` reads ``policies/orders-service.json``."""
    path = POLICIES / f"{name}.json"
    return Policy(path.stem, json.loads(path.read_text(encoding="utf-8")))


__all__ = ["Decision", "Policy", "Request", "evaluate", "lint", "load", "POLICIES"]
