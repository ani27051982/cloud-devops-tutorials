"""Pub/Sub for order events: topology as data, its checks, and a worker that acks, nacks and extends.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import yaml

LESSON = Path(__file__).resolve().parents[1]


def load(name: str = "pubsub") -> dict:
    return yaml.safe_load((LESSON / "config" / f"{name}.yaml").read_text())
