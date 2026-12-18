"""Lesson 12 unit tests: the Go tests, the CRD against the Go types, schema checks and the operator's RBAC.

Author: Animesh Kumar Dubey
"""

import os
import re
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import by_kind, need, one, sh

LESSON = Path(__file__).resolve().parents[2]
OPERATOR = LESSON / "operator"


def crd() -> dict:
    return one(kl.docs(LESSON / "config" / "crd"), "CustomResourceDefinition")


def json_fields(go_type: str) -> set[str]:
    """The json tag names of one struct in api/v1alpha1/types.go."""
    src = (OPERATOR / "api" / "v1alpha1" / "types.go").read_text()
    body = re.search(rf"type {go_type} struct \{{(.*?)\n\}}", src, re.S)
    assert body, f"struct {go_type} not found"
    return {m for m in re.findall(r'json:"([^,"]*)', body.group(1)) if m}


def test_go_vet_and_go_test():
    need("go")
    unformatted = sh(["gofmt", "-l", "."], cwd=OPERATOR).stdout.strip()
    assert not unformatted, f"gofmt would change: {unformatted}"
    sh(["go", "vet", "./..."], cwd=OPERATOR, timeout=900)
    # CI sets OPERATOR_COVERPROFILE to gate the operator's line coverage from this same run.
    cover = os.environ.get("OPERATOR_COVERPROFILE")
    out = sh(["go", "test", "-count=1", *([f"-coverprofile={cover}"] if cover else []), "./..."], cwd=OPERATOR,
             timeout=900)
    print(out.stdout)


def test_go_module_pins():
    gomod = (OPERATOR / "go.mod").read_text()
    assert re.search(r"^go 1\.27(\.\d+)?$", gomod, re.M)
    assert "sigs.k8s.io/controller-runtime v0.25.2" in gomod
    assert "k8s.io/api v0.37.2" in gomod


def test_crd_schema_matches_the_go_types():
    schema = crd()["spec"]["versions"][0]["schema"]["openAPIV3Schema"]["properties"]
    assert set(schema["spec"]["properties"]) == json_fields("OrderServiceSpec")
    assert set(schema["status"]["properties"]) == json_fields("OrderServiceStatus")
    assert schema["spec"]["required"] == ["image"], "image is the only field without omitempty"
    assert schema["spec"]["properties"]["replicas"]["default"] == 1
    types = (OPERATOR / "api" / "v1alpha1" / "types.go").read_text()
    assert re.search(r"DefaultReplicas int32 = 1\b", types), "the Go default must equal the CRD default"
    assert 'Group: "cdt.example.com", Version: "v1alpha1"' in types


def test_crd_schema_is_structural():
    """The rules the API server enforces for apiextensions.k8s.io/v1 schemas, checked before a cluster sees it."""
    def walk(node: dict, path: str) -> None:
        assert "type" in node, f"{path}: every node needs a type"
        if node["type"] == "object":
            for name, child in node.get("properties", {}).items():
                walk(child, f"{path}.{name}")
            assert set(node.get("required", [])) <= set(node.get("properties", {})), f"{path}: required unknown field"
        if node["type"] == "array":
            walk(node["items"], f"{path}[]")
            if node.get("x-kubernetes-list-type") == "map":
                assert set(node["x-kubernetes-list-map-keys"]) <= set(node["items"].get("required", [])), (
                    f"{path}: map keys must be required")
        if "default" in node:
            assert isinstance(node["default"], int) == (node["type"] == "integer"), f"{path}: default has wrong type"

    spec = crd()["spec"]
    assert [v["name"] for v in spec["versions"] if v["storage"]] == ["v1alpha1"], "exactly one storage version"
    walk(spec["versions"][0]["schema"]["openAPIV3Schema"], "openAPIV3Schema")


def test_crd_subresources():
    version = crd()["spec"]["versions"][0]
    assert version["subresources"]["status"] == {}
    assert version["subresources"]["scale"] == {"specReplicasPath": ".spec.replicas",
                                                 "statusReplicasPath": ".status.readyReplicas"}
    assert crd()["metadata"]["name"] == "orderservices.cdt.example.com"


def test_kubeconform_strict(tmp_path):
    # kubeconform has no schema for CustomResourceDefinition itself (neither the default
    # location nor the CRDs catalog ships one); the CRD is checked structurally below and
    # by the API server in the integration test. The sample is validated against the CRD.
    print(kl.kubeconform(kl.build(LESSON / "config" / "operator")))
    schemas = kl.crd_to_schema_dir(crd(), tmp_path)
    print(kl.kubeconform(kl.build(LESSON / "config" / "samples"), schema_dirs=(schemas,)))


@pytest.mark.parametrize("bad", [
    {"replicas": 11, "image": "orders:dev"},
    {"replicas": 2},
    {"image": "orders:dev", "replica": 2},
], ids=["too-many-replicas", "no-image", "typo-in-field"])
def test_invalid_samples_are_rejected_by_the_crd_schema(tmp_path, bad):
    import yaml
    schemas = kl.crd_to_schema_dir(crd(), tmp_path)
    doc = {"apiVersion": "cdt.example.com/v1alpha1", "kind": "OrderService", "metadata": {"name": "x"}, "spec": bad}
    with pytest.raises(AssertionError, match="kubeconform failed"):
        kl.kubeconform(yaml.safe_dump(doc), schema_dirs=(schemas,))


def test_cluster_role_covers_exactly_what_the_controller_does():
    rules = one(kl.docs(LESSON / "config" / "operator"), "ClusterRole", "orders-operator")["rules"]
    granted = {(g, r, v) for rule in rules for g in rule["apiGroups"] for r in rule["resources"] for v in rule["verbs"]}
    for verb in ("get", "list", "watch"):
        assert ("cdt.example.com", "orderservices", verb) in granted
        assert ("apps", "deployments", verb) in granted
        assert ("", "services", verb) in granted
    for verb in ("create", "update", "patch"):
        assert ("apps", "deployments", verb) in granted
        assert ("", "services", verb) in granted
    assert ("cdt.example.com", "orderservices/status", "update") in granted
    assert not any(v in {"*", "delete", "deletecollection", "escalate", "bind"} for _, _, v in granted)
    assert not any(r in {"secrets", "*"} for _, r, _ in granted)
    assert ("cdt.example.com", "orderservices", "update") not in granted, "the operator never writes the spec"


def test_operator_deployment_uses_the_kind_loaded_image():
    deploy = one(kl.docs(LESSON / "config" / "operator"), "Deployment", "orders-operator")
    (c,) = kl.containers(deploy)
    assert (c["image"], c["imagePullPolicy"]) == ("orders-operator:dev", "IfNotPresent")
    assert deploy["spec"]["replicas"] == 1 and "--leader-elect=false" in c["args"]
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    binding = one(kl.docs(LESSON / "config" / "operator"), "ClusterRoleBinding")
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": "orders-operator",
                                    "namespace": "orders-operator"}]


def test_dockerfile_builds_a_static_nonroot_binary():
    text = (OPERATOR / "Dockerfile").read_text()
    assert "FROM golang:1.27 AS builder" in text
    assert "CGO_ENABLED=0" in text
    assert "FROM gcr.io/distroless/static-debian12:nonroot" in text and "USER 65532:65532" in text
    assert "orders-operator" in by_kind(kl.docs(LESSON / "config" / "operator"), "Deployment")[0]["metadata"]["name"]
