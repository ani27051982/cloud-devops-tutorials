"""Cloud Storage for the order exports: bucket baseline, lifecycle bill, V4 signed URLs, generations.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1]


def bucket_config() -> dict:
    return json.loads((LESSON / "config" / "bucket.json").read_text())
