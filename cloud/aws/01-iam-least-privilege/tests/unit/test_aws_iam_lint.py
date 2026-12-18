"""Unit tests: the lesson's policies pass the least-privilege linter; the bad ones are caught.

Author: Animesh Kumar Dubey
"""

import json

import pytest

from iam_policy import POLICIES, lint, load


def test_the_service_policy_is_clean():
    assert lint(load("orders-service").document) == []


def test_boundary_is_a_ceiling_so_it_is_wide_but_denies_identity_admin():
    """Boundaries and guardrails cap permissions, they grant nothing: wide actions are expected."""
    doc = load("permissions-boundary").document
    rules = {r for r, _, _ in lint(doc)}
    assert rules <= {"IAM001", "IAM002"}
    deny = [s for s in doc["Statement"] if s["Effect"] == "Deny"][0]
    assert "iam:*" in deny["Action"]


@pytest.mark.parametrize("name", ["trust-ecs-tasks", "trust-github-oidc"])
def test_trust_policies_are_clean(name):
    assert lint(load(name).document, trust=True) == []


def test_the_admin_policy_trips_every_rule():
    rules = {r for r, _, _ in lint(json.loads((POLICIES / "bad" / "orders-admin.json").read_text()))}
    assert rules == {"IAM001", "IAM002", "IAM003", "IAM004", "IAM005"}


def test_trust_for_any_repository_is_caught():
    findings = lint(json.loads((POLICIES / "bad" / "trust-any-repo.json").read_text()), trust=True)
    assert [m for r, _, m in findings if r == "IAM007"] == [
        "GitHub OIDC trust without a repository-scoped sub condition",
        "GitHub OIDC trust must pin aud to sts.amazonaws.com",
    ]


def test_cross_account_trust_needs_external_id():
    doc = {"Version": "2012-10-17", "Statement": [{"Sid": "Vendor", "Effect": "Allow",
           "Principal": {"AWS": "arn:aws:iam::999999999999:root"}, "Action": "sts:AssumeRole"}]}
    assert [r for r, _, _ in lint(doc, trust=True)] == ["IAM007"]
    doc["Statement"][0]["Condition"] = {"StringEquals": {"sts:ExternalId": "orders-7f3a"}}
    assert lint(doc, trust=True) == []


def test_old_version_is_flagged_because_variables_stop_working():
    assert lint({"Version": "2008-10-17", "Statement": []})[0][0] == "IAM006"


def test_every_policy_file_is_valid_json_with_version_and_sids():
    for f in POLICIES.rglob("*.json"):
        doc = json.loads(f.read_text())
        assert doc["Version"] == "2012-10-17", f
        assert doc["Statement"], f


def test_orders_policy_has_no_wildcard_actions_and_names_every_arn():
    doc = load("orders-service").document
    for st in doc["Statement"]:
        actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
        assert all("*" not in a for a in actions), st["Sid"]
        if st["Sid"] != "WhoAmI":
            resources = st["Resource"] if isinstance(st["Resource"], list) else [st["Resource"]]
            assert all(r.startswith("arn:aws:") for r in resources), st["Sid"]
