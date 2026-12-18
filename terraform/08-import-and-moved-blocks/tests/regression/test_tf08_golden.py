"""Lesson 08 regression: inventory (offline) and the refactor plan (needs init).

Author: Animesh Kumar Dubey

The plan golden is the v2 plan over v1's state: addresses, actions and previous addresses only
(values are random pet names), so it pins exactly which objects move and that none is destroyed.
"""

from pathlib import Path

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


def test_refactor_plan_matches_golden(workdir):
    root = workdir(LESSON / "refactor/v1", name="refactor")
    tf = tfkit.TF(root)
    tf.init()
    tf.apply()
    tfkit.swap_config(root, LESSON / "refactor/v2")
    tf.init()
    plan = tfkit.normalise_plan(tf.plan_json(), values=False)
    tfkit.golden_json(__file__, "plan-refactor.json", plan["resource_changes"])
    tf.destroy()
