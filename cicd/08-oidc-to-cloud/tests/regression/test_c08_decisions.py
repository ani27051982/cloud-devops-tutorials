"""Regression test for the OIDC lesson: the full allow/deny matrix and the linter's messages for every trust setting.

Author: Animesh Kumar Dubey

A change to the checker or to a policy file that admits a new token, or stops
admitting one, shows up as a diff in golden/decision-matrix.json.
"""

import json
from pathlib import Path

import yaml

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
oidc = cicdkit.load_module(LESSON / "scripts" / "oidc_policy.py")
CLAIMS = {p.stem: json.loads(p.read_text()) for p in sorted((LESSON / "claims").glob("*.json"))}
BAD = LESSON / "fixtures" / "bad-policies"
GOOD = {"aws": "policies/aws/trust-policy.json", "azure": "policies/azure/federated-credential.json",
        "gcp": "policies/gcp/provider.yaml"}
BINDING = "policies/gcp/iam-binding.yaml"


def row(cloud: str, policy_path: str, binding_path: str | None) -> dict:
    policy = oidc.load(LESSON / policy_path)
    binding = oidc.load(LESSON / binding_path) if binding_path else None
    return {"files": [p for p in (policy_path, binding_path) if p],
            "lint": oidc.lint(cloud, policy, binding),
            "decisions": {name: "allow" if oidc.decide(cloud, policy, c, binding) else "deny"
                          for name, c in CLAIMS.items()}}


def test_decision_matrix_golden():
    cases = yaml.safe_load((BAD / "cases.yaml").read_text())
    out = {}
    for cloud, path in GOOD.items():
        binding = BINDING if cloud == "gcp" else None
        out[f"{cloud}/good"] = row(cloud, path, binding)
        for name, case in cases[cloud].items():
            bad = f"fixtures/bad-policies/{cloud}/{name}"
            if case.get("replaces") == "binding":
                out[f"{cloud}/{name}"] = row(cloud, path, bad)
            else:
                out[f"{cloud}/{name}"] = row(cloud, bad, binding)
    golden(__file__, "decision-matrix.json", out)
