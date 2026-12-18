"""Regression test for the reusable-workflows lesson: the callee's public contract as a golden file.

Author: Animesh Kumar Dubey

Every caller depends on this contract, so any change to it (a new required input,
a renamed output) must show up in review as a golden-file diff.
"""

from pathlib import Path

import yaml

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
contract = cicdkit.load_module(LESSON / "scripts" / "contract.py")


def test_contract_golden():
    c = contract.workflow_contract(cicdkit.load_workflow(LESSON / "workflows" / "reusable-go-ci.yml"))
    action = yaml.safe_load((LESSON / "actions" / "setup-go-cached" / "action.yml").read_text())
    golden(__file__, "contract.json", {
        "reusable-go-ci.yml": {
            "inputs": {k: {"type": v["type"], "required": v.get("required", False), "default": v.get("default")}
                       for k, v in c["inputs"].items()},
            "secrets": {k: {"required": (v or {}).get("required", False)} for k, v in c["secrets"].items()},
            "outputs": sorted(c["outputs"]),
        },
        "actions/setup-go-cached": {
            "inputs": {k: {"required": v.get("required", False), "default": v.get("default")} for k, v in action["inputs"].items()},
            "outputs": sorted(action["outputs"]),
        },
    })
