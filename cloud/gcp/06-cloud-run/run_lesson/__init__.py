"""The orders service on Cloud Run: the service YAML, its checks, and the container contract.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import yaml

LESSON = Path(__file__).resolve().parents[1]


def load(name: str = "orders") -> dict:
    return yaml.safe_load((LESSON / "service" / f"{name}.yaml").read_text())


def container(svc: dict) -> dict:
    return svc["spec"]["template"]["spec"]["containers"][0]
