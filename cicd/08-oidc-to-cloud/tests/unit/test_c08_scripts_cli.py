"""Unit tests for the corners of oidc_policy.py and its command line, run in-process.

Author: Animesh Kumar Dubey
"""

import copy
import json
import runpy
import sys
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
SCRIPT = LESSON / "scripts" / "oidc_policy.py"
oidc = cicdkit.load_module(SCRIPT)
POLICIES = LESSON / "policies"
AWS = oidc.load(POLICIES / "aws" / "trust-policy.json")
PROVIDER = oidc.load(POLICIES / "gcp" / "provider.yaml")
BINDING = oidc.load(POLICIES / "gcp" / "iam-binding.yaml")
PROD = json.loads((LESSON / "claims" / "prod-deploy.json").read_text())
POOL = "projects/123456789012/locations/global/workloadIdentityPools/github"


def test_aws_ignores_a_token_from_another_issuer():
    assert oidc.aws_allows(AWS, PROD)
    assert not oidc.aws_allows(AWS, {**PROD, "iss": "https://gitlab.example.com"})


def test_aws_lint_skips_deny_and_other_providers_and_wants_aud():
    policy = copy.deepcopy(AWS)
    allow = policy["Statement"][0]
    del allow["Condition"]["StringEquals"]["token.actions.githubusercontent.com:aud"]
    policy["Statement"] += [
        {"Effect": "Deny", "Principal": {"Federated": allow["Principal"]["Federated"]}, "Action": "sts:*"},
        {"Effect": "Allow", "Principal": {"Federated": "arn:aws:iam::1:oidc-provider/gitlab.example.com"},
         "Action": "sts:AssumeRoleWithWebIdentity"},
    ]
    assert oidc.aws_lint(policy) == ["GitHubActionsOrdersProduction: no StringEquals condition on aud"]


def test_a_single_statement_object_counts():
    single = {"Statement": AWS["Statement"][0]}
    assert oidc.aws_lint(single) == [] and oidc.aws_allows(single, PROD)


def test_cel_error_value_and_trailing_text():
    assert repr(oidc.ERROR) == "<error>"
    with pytest.raises(oidc.PolicyError, match="attributeCondition: unexpected 'true'"):
        oidc.cel("true true", {})


def test_gcp_attribute_mapping_rules():
    with pytest.raises(oidc.PolicyError, match="only assertion.<claim> is modelled"):
        oidc.gcp_attributes({"attributeMapping": {"google.subject": "assertion.sub + 'x'"}}, PROD)
    with pytest.raises(oidc.PolicyError, match="attributeMapping must map google.subject"):
        oidc.gcp_attributes({"attributeMapping": {"attribute.repository": "assertion.repository"}}, PROD)
    attrs = oidc.gcp_attributes(PROVIDER, {"sub": "s"})
    assert attrs == {"google.subject": "s"}, "claims the token lacks are left out"


def test_gcp_rejects_a_token_from_another_issuer():
    assert oidc.gcp_allows(PROVIDER, BINDING, PROD)
    assert not oidc.gcp_allows(PROVIDER, BINDING, {**PROD, "iss": "https://gitlab.example.com"})


def test_gcp_lint_issuer_roles_and_wide_members():
    provider = copy.deepcopy(PROVIDER)
    provider["oidc"]["issuerUri"] = "https://gitlab.example.com"
    binding = {"bindings": [
        {"role": "roles/viewer", "members": [f"principalSet://iam.googleapis.com/{POOL}/*"]},
        {"role": "roles/iam.workloadIdentityUser",
         "members": [f"principalSet://iam.googleapis.com/{POOL}/attribute.repository_owner/example-org",
                     "user:someone@example.com"]},
    ]}
    assert oidc.gcp_lint(provider, binding) == [
        "provider issuerUri must be https://token.actions.githubusercontent.com",
        f"binding member principalSet://iam.googleapis.com/{POOL}/attribute.repository_owner/example-org "
        "is not limited to one repository"]


def test_main_aws_prints_a_table(capsys):
    claims = sorted((LESSON / "claims").glob("*.json"))
    assert oidc.main(["aws", str(POLICIES / "aws" / "trust-policy.json"), *map(str, claims)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == len(claims)
    assert [line.split()[:2] for line in out if line.startswith("allow")] == [["allow", "prod-deploy"]]
    assert "deny   pull-request" in "\n".join(out)


def test_main_gcp_with_a_binding(capsys):
    code = oidc.main(["gcp", str(POLICIES / "gcp" / "provider.yaml"), "--binding", str(POLICIES / "gcp" / "iam-binding.yaml"),
                      str(LESSON / "claims" / "prod-deploy.json")])
    assert code == 0
    assert capsys.readouterr().out.split() == ["allow", "prod-deploy", PROD["sub"]]


def test_main_reports_problems(tmp_path, capsys):
    cred = tmp_path / "cred.json"
    cred.write_text(json.dumps({"issuer": oidc.ISSUER, "subject": "repo:example-org/orders:ref:refs/heads/main",
                                "audiences": ["api://AzureADTokenExchange"]}))
    assert oidc.main(["azure", str(cred)]) == 1
    assert capsys.readouterr().out.startswith("problem: subject 'repo:example-org/orders:ref:refs/heads/main' names a branch")


def test_main_input_errors(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert oidc.main(["aws", str(POLICIES / "aws" / "trust-policy.json"), str(bad)]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    with pytest.raises(SystemExit) as done:
        oidc.main(["gcp", str(POLICIES / "gcp" / "provider.yaml")])
    assert done.value.code == 2 and "gcp needs --binding" in capsys.readouterr().err


def test_runs_as_a_program(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "azure", str(POLICIES / "azure" / "federated-credential.json")])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert done.value.code == 0 and capsys.readouterr().out == ""
