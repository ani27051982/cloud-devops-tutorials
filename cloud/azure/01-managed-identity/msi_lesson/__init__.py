"""Managed identity for the orders service: credential choice and role assignment checks.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1]


def load(name: str) -> dict:
    """A role assignment file from roles/, by name without .json."""
    return json.loads((LESSON / "roles" / f"{name}.json").read_text())
