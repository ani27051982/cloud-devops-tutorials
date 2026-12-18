"""Blob Storage for order exports: account baseline, lifecycle, SAS, leases and etags.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1]


def config(name: str) -> dict:
    """A JSON file from config/, by name without .json."""
    return json.loads((LESSON / "config" / f"{name}.json").read_text())
