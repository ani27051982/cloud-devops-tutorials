"""Firestore for orders: transactions, batched writes, queries and the indexes they need.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

import yaml

LESSON = Path(__file__).resolve().parents[1]


def index_file(name: str = "firestore.indexes") -> dict:
    return json.loads((LESSON / "config" / f"{name}.json").read_text())


def queries() -> list[dict]:
    return yaml.safe_load((LESSON / "config" / "queries.yaml").read_text())["queries"]
