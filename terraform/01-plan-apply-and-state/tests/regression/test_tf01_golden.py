"""Lesson 01 regression: what the configuration declares (offline) and the normalised plan (needs init).

Author: Animesh Kumar Dubey

The plan golden keeps addresses, actions and the values known at plan time; versions,
timestamps and random values are not in it, so it is the same on every run.
"""

from pathlib import Path

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


def test_first_plan_matches_golden(workdir):
    tf = tfkit.TF(workdir(LESSON))
    tf.init()
    plan = tf.plan_json("-var", "environment=dev")
    tfkit.golden_json(__file__, "plan-dev.json", tfkit.normalise_plan(plan))
