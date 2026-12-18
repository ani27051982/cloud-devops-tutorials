"""S3 for the orders exports bucket: a secure baseline, versioning, lifecycle, presigned URLs.

Author: Animesh Kumar Dubey

``bucket.py`` applies the configuration in ``config/`` with boto3; ``checks.py`` is the
reviewer's rules for that configuration; ``cost.py`` turns a lifecycle into a monthly bill.
"""

from __future__ import annotations

import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config"


def config(name: str, **variables: str) -> dict:
    """``config("bucket-policy", bucket=..., kms_key_arn=...)`` reads and fills ``config/<name>.json``."""
    text = (CONFIG / f"{name}.json").read_text(encoding="utf-8")
    for k, v in variables.items():
        text = text.replace("${" + k + "}", v)
    return json.loads(text)
