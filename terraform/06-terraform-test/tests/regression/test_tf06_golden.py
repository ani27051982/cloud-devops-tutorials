"""Lesson 06 regression: inventory and the catalogue of test runs (offline).

Author: Animesh Kumar Dubey

A run that disappears, or one that silently stops expecting a failure, shows up as a diff.
"""

from pathlib import Path

import hclrules
import tfkit

LESSON = Path(__file__).resolve().parents[2]


def test_inventory_matches_golden():
    tfkit.golden_json(__file__, "inventory.json", hclrules.inventory(LESSON))


def test_test_catalogue_matches_golden():
    catalogue = {}
    for f in sorted((LESSON / "modules/artifact-bucket/tests").glob("*.tftest.hcl")):
        runs = {}
        for name, run in hclrules.labelled(hclrules.load(f).get("run", [])):
            runs[name] = {"command": run.get("command", "apply"), "asserts": len(run.get("assert", [])),
                          "expect_failures": run.get("expect_failures", []),
                          "overrides": len(run.get("override_data", [])) + len(run.get("override_resource", []))}
        catalogue[f.name] = runs
    tfkit.golden_json(__file__, "test-catalogue.json", catalogue)
