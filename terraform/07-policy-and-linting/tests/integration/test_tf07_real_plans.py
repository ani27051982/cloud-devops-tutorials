"""Lesson 07 integration: real plan JSON for good/ and bad/, checked by conftest and Checkov.

Author: Animesh Kumar Dubey

Also proves the hand-written fixtures in policy/testdata are faithful: the real bad plan produces
exactly the same deny messages as policy/testdata/bad-plan.json.
"""

import json
from pathlib import Path

import lintkit
import tfkit

LESSON = Path(__file__).resolve().parents[2]
# Checks that need no cross-resource graph. CKV_AWS_23 (rule description) is left out: Checkov reports it
# on the HCL (see the unit test) but not on a plan, where AWS fills in an empty description.
LOCAL_CHECKS = {"CKV_AWS_24", "CKV_AWS_79", "CKV_AWS_8"}


def _plan(root: Path, name: str, endpoint: str) -> None:
    tf = tfkit.TF(root / name, env={"TF_VAR_aws_endpoint": endpoint})
    tf.init()
    plan = tf.plan_json()
    (root / f"{name}-plan.json").write_text(json.dumps(plan))


def test_real_plans_against_the_policies(moto, workdir):
    root = workdir(LESSON)
    for name in ("good", "bad"):
        _plan(root, name, moto)

    real = lintkit.conftest_failures(root, "policy", ["good-plan.json", "bad-plan.json"])
    fixture = lintkit.conftest_failures(LESSON, "policy", ["policy/testdata/bad-plan.json"])
    assert real["good-plan.json"] == []
    assert real["bad-plan.json"] == fixture["policy/testdata/bad-plan.json"]
    assert len(real["bad-plan.json"]) == 7

    good = lintkit.checkov_plan(LESSON, root, "good-plan.json")
    bad = lintkit.checkov_plan(LESSON, root, "bad-plan.json")
    assert not {c for c, _ in good["failed"]} & LOCAL_CHECKS, good["failed"]
    assert LOCAL_CHECKS <= {c for c, _ in bad["failed"]}, bad["failed"]
