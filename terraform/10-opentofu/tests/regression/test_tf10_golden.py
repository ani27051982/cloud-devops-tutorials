"""Lesson 10 regression: one golden plan, produced by Terraform and by OpenTofu.

Author: Animesh Kumar Dubey

Variables are left out of the comparison: OpenTofu also sees state_passphrase (from encryption.tofu).
"""

from pathlib import Path

import pytest

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]
PASSPHRASE = "regression-only-dummy-passphrase"


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


@pytest.mark.parametrize("binary", ["terraform", "tofu"])
def test_both_tools_produce_the_golden_plan(workdir, binary):
    tf = tfkit.TF(workdir(LESSON, name=binary), binary=binary, env={"TF_VAR_state_passphrase": PASSPHRASE})
    tf.init()
    plan = tfkit.normalise_plan(tf.plan_json())
    plan.pop("variables")
    tfkit.golden_json(__file__, "plan-dev.json", plan)
