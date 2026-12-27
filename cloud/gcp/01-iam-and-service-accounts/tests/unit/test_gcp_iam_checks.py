"""Unit: the policy, service account and workload identity provider checks.

Author: Animesh Kumar Dubey
"""

from gcpiam_lesson import load
from gcpiam_lesson.checks import check_policy, check_provider, check_service_accounts

SAS = load("policies", "service-accounts")


def codes(problems):
    return sorted({p.split()[0] for p in problems})


def test_lesson_documents_are_clean():
    assert check_policy(load("policies", "orders-prod")) == []
    assert check_service_accounts(SAS["lesson"]) == []
    assert check_provider(load("wif", "github-provider")) == []


def test_first_draft_policy():
    problems = check_policy(load("policies", "first-draft"))
    assert codes(problems) == [f"GI00{i}" for i in range(1, 10)] + ["GI010"]
    assert len(problems) == 12


def test_first_draft_service_accounts_and_provider():
    assert codes(check_service_accounts(SAS["first-draft"])) == ["SA001", "SA002"]
    assert codes(check_provider(load("wif", "first-draft-provider"))) == ["WI002", "WI004"]


def test_condition_that_does_not_pin_the_repository():
    p = load("wif", "github-provider") | {"attributeCondition": 'assertion.ref == "refs/heads/main"'}
    assert codes(check_provider(p)) == ["WI003"]


def test_a_deny_condition_may_only_use_resource_tags():
    """The API refuses a denialCondition on resource.name; allow bindings may use it."""
    pol = load("policies", "orders-prod")
    pol["deny"][0]["denialCondition"]["expression"] = 'resource.name.startsWith("projects/_/buckets/orders-exports/")'
    assert codes(check_policy(pol)) == ["GI011"]
    pol["deny"][0]["denialCondition"]["expression"] = '!resource.matchTag("orders-prod/env", "test") && resource.hasTagKey("orders-prod/data")'
    assert check_policy(pol) == []


def test_custom_roles_are_known_and_conditional_duplicates_are_allowed():
    pol = {"attachments": {"projects/p": {"version": 3, "bindings": [
        {"role": "projects/p/roles/ordersReader", "members": ["group:g@acme.example"]},
        {"role": "roles/storage.objectViewer", "members": ["group:g@acme.example"],
         "condition": {"title": "a", "expression": 'resource.name.startsWith("a")'}},
        {"role": "roles/storage.objectViewer", "members": ["group:h@acme.example"],
         "condition": {"title": "b", "expression": 'resource.name.startsWith("b")'}}]}}}
    assert check_policy(pol) == []


def test_impersonation_on_one_service_account_is_fine():
    pol = load("policies", "orders-prod")
    sa_level = [at for at in pol["attachments"] if "/serviceAccounts/" in at]
    assert len(sa_level) == 2 and check_policy(pol) == []
