"""Lesson 09 regression: inventory (offline) and the normalised default plan (needs init, no Docker calls at plan).

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


def test_default_plan_matches_golden(workdir):
    tf = tfkit.TF(workdir(LESSON))
    tf.init()
    tfkit.golden_json(__file__, "plan-default.json", tfkit.normalise_plan(tf.plan_json()))
