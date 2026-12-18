"""Lesson 05 regression: inventory (offline) and four normalised plans, dev and prod in both layouts.

Author: Animesh Kumar Dubey

The module's resources plan identically in both layouts; the layouts differ only in the
workspace guard and in how the prod-only runbook is addressed (runbook vs runbook[0]).
"""

from pathlib import Path

import pytest

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


@pytest.mark.parametrize("env", ["dev", "prod"])
def test_plans_match_golden_and_the_module_part_is_identical(workdir, env):
    root = workdir(LESSON)
    folder = tfkit.TF(root / "dir-per-env/envs" / env)
    folder.init()
    a = tfkit.normalise_plan(folder.plan_json())
    tfkit.golden_json(__file__, f"plan-dir-per-env-{env}.json", a)

    ws = tfkit.TF(root / "workspaces")
    ws.init()
    ws.run("workspace", "new", env)
    b = tfkit.normalise_plan(ws.plan_json(f"-var-file=env/{env}.tfvars"))
    tfkit.golden_json(__file__, f"plan-workspaces-{env}.json", b)

    def module_part(n):
        return [r for r in n["resource_changes"] if r["address"].startswith("module.service.")]
    assert module_part(a) == module_part(b)
