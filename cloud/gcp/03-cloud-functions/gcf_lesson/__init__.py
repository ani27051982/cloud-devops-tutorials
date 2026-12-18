"""Cloud Functions for orders: deploy settings, their checks and the gcloud commands they become.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import yaml

LESSON = Path(__file__).resolve().parents[1]
SOURCE = LESSON / "function" / "main.py"


def deploy_config(name: str) -> dict:
    return yaml.safe_load((LESSON / "deploy" / f"{name}.yaml").read_text())
