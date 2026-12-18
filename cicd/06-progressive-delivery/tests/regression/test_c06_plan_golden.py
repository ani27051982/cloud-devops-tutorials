"""Regression test for the progressive-delivery lesson: the canary plan and the strategy comparison, as golden files.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import yaml

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
cp = cicdkit.load_module(LESSON / "scripts" / "canary_plan.py")


def workload(strategy: str) -> dict:
    return next(d for d in yaml.safe_load_all((LESSON / "manifests" / strategy / "orders.yaml").read_text())
                if d and d["kind"] in ("Deployment", "Rollout"))


def test_canary_plan():
    golden(__file__, "canary-plan.json", cp.plan(workload("canary")))


def test_strategy_comparison():
    golden(__file__, "strategies.json", {s: cp.summary(workload(s)) for s in ("rolling", "canary", "bluegreen")})
