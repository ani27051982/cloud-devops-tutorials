"""Lesson 02 regression: declared inventory (offline) and the normalised dev plan (needs init).

Author: Animesh Kumar Dubey

The token is a fixed dummy so the plan is reproducible; the normaliser prints it as
"(sensitive)" because the variable and the file content are marked sensitive.
"""

from pathlib import Path

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


def test_dev_plan_matches_golden(workdir):
    tf = tfkit.TF(workdir(LESSON))
    tf.init()
    plan = tf.plan_json("-var", "api_token=regression-only-dummy-token")
    tfkit.golden_json(__file__, "plan-dev.json", tfkit.normalise_plan(plan))
