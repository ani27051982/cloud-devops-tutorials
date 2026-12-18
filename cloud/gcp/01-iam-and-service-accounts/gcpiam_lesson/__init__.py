"""IAM on Google Cloud: allow and deny policies, conditions, service accounts and workload identity.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1]


def load(folder: str, name: str) -> dict:
    """A JSON document from policies/ or wif/, by name without .json."""
    return json.loads((LESSON / folder / f"{name}.json").read_text())
