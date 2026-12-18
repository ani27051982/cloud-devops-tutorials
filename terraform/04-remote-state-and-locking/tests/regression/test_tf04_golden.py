"""Lesson 04 regression: inventory of the three configurations (offline).

Author: Animesh Kumar Dubey

The plans of this lesson need a running Moto (state in S3), so they are proved by the
integration test, not by a golden file.
"""

from pathlib import Path

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))
