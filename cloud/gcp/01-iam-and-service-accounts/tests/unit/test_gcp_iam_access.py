"""Unit: IAM decisions for the lesson's scenarios, member matching and the deny-first rule.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from gcpiam_lesson import load
from gcpiam_lesson.access import decide, grants, member_matches, v2_permission

POLICIES = load("policies", "orders-prod")
SCENARIOS = load("policies", "scenarios")["scenarios"]
GROUPS = POLICIES["groups"]
WIF = "principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github/subject/repo:acme/orders:ref:refs/heads/main"


@pytest.mark.parametrize("s", SCENARIOS, ids=[s["name"] for s in SCENARIOS])
def test_lesson_policies_decide_every_scenario(s):
    assert decide(POLICIES, s)["decision"] == s["expect"]


def test_deny_wins_over_allow():
    p = copy.deepcopy(POLICIES)
    p["attachments"]["projects/orders-prod"]["bindings"].append(
        {"role": "roles/storage.admin", "members": ["serviceAccount:orders-worker@orders-prod.iam.gserviceaccount.com"]})
    s = next(s for s in SCENARIOS if s["name"] == "worker deletes an export")
    assert decide(p, s)["by"].startswith("deny rule 1")


def test_unevaluable_condition_never_grants_and_still_denies():
    p = copy.deepcopy(POLICIES)
    s = next(s for s in SCENARIOS if s["name"] == "api publishes an order event")
    p["attachments"]["projects/orders-prod"]["bindings"][3]["condition"]["expression"] = 'resource.name.matches("x")'
    assert decide(p, s)["decision"] == "DENY"
    p = copy.deepcopy(POLICIES)
    p["deny"][0]["denialCondition"]["expression"] = 'resource.name.matches("x")'
    s = next(s for s in SCENARIOS if s["name"] == "worker deletes an export")
    assert decide(p, s)["by"].startswith("deny rule 1")


@pytest.mark.parametrize("member,principal,attrs,want", [
    ("allUsers", "anonymous", {}, True),
    ("allAuthenticatedUsers", "anonymous", {}, False),
    ("allAuthenticatedUsers", "user:x@gmail.example", {}, True),
    ("group:orders-oncall@acme.example", "user:dana@acme.example", {}, True),
    ("principalSet://goog/group/orders-oncall@acme.example", "user:dana@acme.example", {}, True),
    ("group:orders-oncall@acme.example", "user:lee@acme.example", {}, False),
    ("domain:acme.example", "user:lee@acme.example", {}, True),
    ("domain:acme.example", "user:lee@acme.example.evil", {}, False),
    ("principal://goog/subject/lee@acme.example", "user:lee@acme.example", {}, True),
    ("principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github/attribute.repository/acme/orders",
     WIF, {"repository": "acme/orders"}, True),
    ("principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github/attribute.repository/acme/orders",
     WIF, {"repository": "acme/website"}, False),
    ("principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/other/*", WIF, {}, False),
    ("principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github/*", WIF, {}, True),
    # a pool of the same name in someone else's project is another pool
    ("principalSet://iam.googleapis.com/projects/999999999999/locations/global/workloadIdentityPools/github/*", WIF, {}, False),
])
def test_member_matching(member, principal, attrs, want):
    assert member_matches(member, principal, attrs, GROUPS) is want


def test_a_condition_with_a_malformed_date_never_grants_and_does_not_crash():
    p = copy.deepcopy(POLICIES)
    p["attachments"]["projects/_/buckets/orders-exports"]["bindings"][2]["condition"]["expression"] = (
        'request.time < timestamp("next year")')
    s = next(s for s in SCENARIOS if s["name"] == "on-call deletes a bad export during an incident")
    assert decide(p, s) == {"decision": "DENY", "by": "no binding grants it"}


def test_the_deny_rule_follows_the_tag_of_the_bucket():
    """Deny conditions see resource tags only; the bucket's objects inherit its tags."""
    s = copy.deepcopy(next(s for s in SCENARIOS if s["name"] == "worker deletes an export"))
    assert decide(POLICIES, s)["by"].startswith("deny rule 1")
    s["within"] = ["projects/orders-prod"]  # an object in a bucket without the tag
    assert decide(POLICIES, s) == {"decision": "DENY", "by": "no binding grants it"}


def test_role_permissions():
    assert grants("roles/storage.objectAdmin", "storage.objects.delete")
    assert not grants("roles/storage.objectCreator", "storage.objects.delete")
    assert grants("roles/editor", "pubsub.topics.publish")
    assert not grants("roles/editor", "storage.buckets.setIamPolicy")
    assert grants("roles/owner", "storage.buckets.setIamPolicy")
    assert grants("roles/viewer", "pubsub.topics.get") and not grants("roles/viewer", "pubsub.topics.publish")
    assert not grants("roles/unknown", "x.y.z")


def test_v2_permission_names():
    assert v2_permission("storage.googleapis.com/objects.delete") == "storage.objects.delete"
    assert v2_permission("iam.googleapis.com/serviceAccountKeys.create") == "iam.serviceAccountKeys.create"
    assert v2_permission("pubsub.topics.publish") == "pubsub.topics.publish"
