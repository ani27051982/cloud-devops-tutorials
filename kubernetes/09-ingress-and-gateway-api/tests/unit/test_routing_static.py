"""Lesson 09 unit tests: Ingress and Gateway API objects are valid and point at real Services.

Author: Animesh Kumar Dubey

The Gateway API objects are validated with kubeconform against the JSON schemas
of the CRDs-catalog (well-known CRDs); the integration test validates them again
against the pinned v1.7.0 CRDs in a real API server.
"""

import re
from pathlib import Path

import yaml

import k8slesson as kl
from testkit import ROOT, by_kind, one

LESSON = Path(__file__).resolve().parents[2]


def services() -> dict:
    return {s["metadata"]["name"]: s for s in by_kind(kl.docs(LESSON / "k8s"), "Service")}


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))
    print(kl.kubeconform(kl.build(LESSON / "gateway"), crd_catalog=True))


def test_every_ingress_backend_is_a_service_port():
    svcs = services()
    for ing in by_kind(kl.docs(LESSON / "k8s"), "Ingress"):
        assert ing["spec"]["ingressClassName"] == "nginx"
        for rule in ing["spec"]["rules"]:
            for p in rule["http"]["paths"]:
                b = p["backend"]["service"]
                assert b["port"]["name"] in {x["name"] for x in svcs[b["name"]]["spec"]["ports"]}


def test_regex_rewrite_is_isolated_in_its_own_ingress():
    docs = kl.docs(LESSON / "k8s")
    plain, rewrite = one(docs, "Ingress", "orders-hosts"), one(docs, "Ingress", "orders-v2-path")
    assert "annotations" not in plain["metadata"]
    ann = rewrite["metadata"]["annotations"]
    assert ann["nginx.ingress.kubernetes.io/rewrite-target"] == "/$2"
    path = rewrite["spec"]["rules"][0]["http"]["paths"][0]
    assert path["pathType"] == "ImplementationSpecific"
    m = re.fullmatch(path["path"], "/v2/version")
    assert m and "/" + m.group(2) == "/version", "the rewrite must turn /v2/version into /version"


def test_httproute_split_and_rewrite():
    docs = kl.docs(LESSON / "gateway")
    route, gw, gc = one(docs, "HTTPRoute"), one(docs, "Gateway"), one(docs, "GatewayClass")
    assert gw["spec"]["gatewayClassName"] == gc["metadata"]["name"]
    parent = route["spec"]["parentRefs"][0]
    assert parent["name"] == gw["metadata"]["name"]
    assert parent["sectionName"] in {lst["name"] for lst in gw["spec"]["listeners"]}
    canary, prefix, default = route["spec"]["rules"]
    assert canary["matches"][0]["headers"][0] == {"name": "x-canary", "value": "true"}
    assert prefix["filters"][0]["urlRewrite"]["path"] == {"type": "ReplacePrefixMatch", "replacePrefixMatch": "/"}
    weights = {b["name"]: b["weight"] for b in default["backendRefs"]}
    assert weights == {"orders-v1": 90, "orders-v2": 10} and sum(weights.values()) == 100
    svcs = services()
    for rule in route["spec"]["rules"]:
        for b in rule["backendRefs"]:
            assert b["port"] in {p["port"] for p in svcs[b["name"]]["spec"]["ports"]}


def test_addons_are_pinned_releases():
    nginx = yaml.safe_load((LESSON / "addons/ingress-nginx/kustomization.yaml").read_text())
    gwapi = yaml.safe_load((LESSON / "addons/gateway-api/kustomization.yaml").read_text())
    assert "/controller-v1.15.1/deploy/static/provider/kind/deploy.yaml" in nginx["resources"][0]
    assert gwapi["resources"] == [
        "https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.7.0/standard-install.yaml"]
    patch = yaml.safe_load((LESSON / "addons/ingress-nginx/on-ingress-ready-node.yaml").read_text())
    assert patch == [{"op": "add", "path": "/spec/template/spec/nodeSelector/ingress-ready", "value": "true"}]


def test_kind_cluster_maps_port_80_of_the_ingress_ready_node():
    cluster = yaml.safe_load((ROOT / "tools" / "kind" / "cluster.yaml").read_text())
    (cp,) = [n for n in cluster["nodes"] if n.get("labels", {}).get("ingress-ready") == "true"]
    assert {"containerPort": 80, "hostPort": 8080, "protocol": "TCP"} in cp["extraPortMappings"]
