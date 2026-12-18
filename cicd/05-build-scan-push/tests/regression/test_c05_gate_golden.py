"""Regression test for the build-scan-push lesson: the gate's decision and summary for every fixture report.

Author: Animesh Kumar Dubey
"""

import datetime as dt
import json
from pathlib import Path

import yaml

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
gate = cicdkit.load_module(LESSON / "scripts" / "trivy_gate.py")
REPORTS = sorted(p for p in (LESSON / "fixtures" / "reports").glob("*.json") if p.stem != "not-a-report")
TODAY = dt.date(2026, 6, 1)


def test_decisions_golden():
    allow = gate.load_allowlist(yaml.safe_load((LESSON / "fixtures" / "allowlists" / "accepts-1001.yaml").read_text()))
    out = {}
    for path in REPORTS:
        report = json.loads(path.read_text())
        out[path.stem] = {"critical": gate.decide(report, ["CRITICAL"], True, [], TODAY),
                          "critical+allowlist": gate.decide(report, ["CRITICAL"], True, allow, TODAY)["passed"],
                          "critical,high": gate.decide(report, ["CRITICAL", "HIGH"], True, [], TODAY)["passed"]}
    golden(__file__, "decisions.json", out)


def test_summary_golden():
    report = json.loads((LESSON / "fixtures" / "reports" / "critical-unfixed.json").read_text())
    text = gate.render(gate.decide(report, ["CRITICAL", "HIGH"], True, [], TODAY), ["CRITICAL", "HIGH"], "orders.tar")
    golden(__file__, "summary-critical-unfixed.md", text)
