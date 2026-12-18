"""Lesson 11 unit tests: schema checks, a small RBAC evaluator over the lesson's Roles, and token mounting.

Author: Animesh Kumar Dubey

The evaluator implements namespaced Role and RoleBinding semantics (apiGroups,
resources with subresources, resourceNames, verbs; an empty subject namespace
means the binding's namespace) so the expected can-i matrix, the same one the
integration test asks the API server, is checked without a cluster.
"""

from pathlib import Path

import pytest

import k8slesson as kl
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]
NS = "shop"

# (service account, verb, api group, resource, name, subresource, namespace, expected)
MATRIX = [
    ("config-reader", "get", "", "configmaps", "orders-config", "", NS, True),
    ("config-reader", "get", "", "configmaps", "orders-flags", "", NS, False),
    ("config-reader", "list", "", "configmaps", "", "", NS, False),
    ("config-reader", "get", "", "secrets", "", "", NS, False),
    ("config-reader", "get", "", "configmaps", "orders-config", "", "default", False),
    ("deployer", "patch", "apps", "deployments", "orders", "", NS, True),
    ("deployer", "patch", "apps", "deployments", "orders", "scale", NS, True),
    ("deployer", "watch", "apps", "deployments", "", "", NS, True),
    ("deployer", "patch", "apps", "deployments", "payments", "", NS, False),
    ("deployer", "create", "apps", "deployments", "", "", NS, False),
    ("deployer", "delete", "apps", "deployments", "orders", "", NS, False),
    ("deployer", "list", "", "secrets", "", "", NS, False),
    ("deployer", "create", "", "pods", "", "exec", NS, False),
    ("orders", "get", "", "configmaps", "orders-config", "", NS, False),
    ("orders", "list", "", "pods", "", "", NS, False),
    ("default", "get", "", "configmaps", "orders-config", "", NS, False),
]


def docs() -> list[dict]:
    return kl.docs(LESSON / "k8s")


def can(sa: str, verb: str, group: str, resource: str, name: str, sub: str, ns: str) -> bool:
    d = docs()
    roles = {r["metadata"]["name"]: r for r in by_kind(d, "Role")}
    full = f"{resource}/{sub}" if sub else resource
    for rb in by_kind(d, "RoleBinding"):
        if ns != NS:  # every binding in the lesson lives in the lesson's namespace
            continue
        if not any(s["kind"] == "ServiceAccount" and s["name"] == sa and s.get("namespace", NS) == NS
                   for s in rb["subjects"]):
            continue
        assert rb["roleRef"]["kind"] == "Role"
        for rule in roles[rb["roleRef"]["name"]]["rules"]:
            if (group in rule["apiGroups"] and full in rule["resources"] and verb in rule["verbs"]
                    and (not rule.get("resourceNames") or name in rule["resourceNames"])):
                return True
    return False


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))


@pytest.mark.parametrize("sa,verb,group,resource,name,sub,ns,expected", MATRIX,
                         ids=[f"{m[0]}-{m[1]}-{m[3]}{'/' + m[5] if m[5] else ''}-{m[4] or 'any'}-{m[6]}" for m in MATRIX])
def test_can_i_matrix(sa, verb, group, resource, name, sub, ns, expected):
    assert can(sa, verb, group, resource, name, sub, ns) is expected


def test_no_wildcards_no_secrets_no_cluster_scope():
    d = docs()
    assert not by_kind(d, "ClusterRole") and not by_kind(d, "ClusterRoleBinding")
    for role in by_kind(d, "Role"):
        for rule in role["rules"]:
            assert "*" not in rule["verbs"] + rule["resources"] + rule["apiGroups"], role["metadata"]["name"]
            assert "secrets" not in rule["resources"]
            assert not ({"escalate", "bind", "impersonate"} & set(rule["verbs"]))


def test_resource_names_are_never_combined_with_list_or_watch():
    for role in by_kind(docs(), "Role"):
        for rule in role["rules"]:
            if rule.get("resourceNames"):
                assert not ({"list", "watch", "create", "deletecollection"} & set(rule["verbs"])), (
                    "resourceNames cannot restrict list, watch or create; the rule would read as narrower than it is")


def test_subjects_follow_the_binding_into_any_namespace():
    # In the plain files the subject has no namespace (RBAC then uses the binding's namespace),
    # so `kubectl apply -n X -k k8s` works; a kustomize namespace sets both to the same value.
    for rb in by_kind(docs(), "RoleBinding"):
        assert all("namespace" not in s for s in rb["subjects"]), rb["metadata"]["name"]
    for rb in by_kind(kl.docs(LESSON / "k8s", namespace="anywhere"), "RoleBinding"):
        assert all(s.get("namespace", "anywhere") == "anywhere" for s in rb["subjects"]), rb["metadata"]["name"]


def test_no_pod_gets_an_automatic_token():
    d = docs()
    for sa in by_kind(d, "ServiceAccount"):
        assert sa["automountServiceAccountToken"] is False, sa["metadata"]["name"]
    for kind in ("Deployment", "Job"):
        for w in by_kind(d, kind):
            spec = kl.pod_spec(w)
            assert spec["automountServiceAccountToken"] is False
            assert spec["serviceAccountName"] != "default"


def test_the_one_token_is_projected_short_lived_and_read_only():
    job = one(docs(), "Job", "config-check")
    spec = kl.pod_spec(job)
    (vol,) = [v for v in spec["volumes"] if "projected" in v]
    token = next(s["serviceAccountToken"] for s in vol["projected"]["sources"] if "serviceAccountToken" in s)
    assert token["expirationSeconds"] <= 3600
    mount = next(m for m in kl.containers(job)[0]["volumeMounts"] if m["name"] == vol["name"])
    assert mount["readOnly"] is True
    assert spec["serviceAccountName"] == "config-reader"
