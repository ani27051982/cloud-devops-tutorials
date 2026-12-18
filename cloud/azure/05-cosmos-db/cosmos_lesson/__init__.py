"""Cosmos DB (NoSQL API) for orders: partition key choice, RU budget, etags and batches.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1]


def container_definition() -> dict:
    return json.loads((LESSON / "container.json").read_text())
