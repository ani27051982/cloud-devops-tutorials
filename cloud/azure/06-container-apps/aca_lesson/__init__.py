"""The orders service on Azure Container Apps: the app YAML, its checks and a local prober.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import yaml

LESSON = Path(__file__).resolve().parents[1]


def load(name: str) -> dict:
    """An app definition from app/, by name without .yaml."""
    return yaml.safe_load((LESSON / "app" / f"{name}.yaml").read_text())
