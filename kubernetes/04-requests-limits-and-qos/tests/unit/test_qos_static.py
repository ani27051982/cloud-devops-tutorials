"""Lesson 04 unit tests: each Deployment lands in the QoS class its name says, computed from the manifest.

Author: Animesh Kumar Dubey

``qos_class`` implements the kubelet's rule (pkg/apis/core/helper/qos): Guaranteed
when every container has CPU and memory limits equal to its requests, BestEffort
when no container has any request or limit, Burstable otherwise.
"""

import re
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]
UNITS = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "K": 10**3, "M": 10**6, "G": 10**9, "": 1}


def qos_class(pod_spec: dict) -> str:
    containers = pod_spec["containers"] + pod_spec.get("initContainers", [])
    res = [c.get("resources", {}) for c in containers]
    if not any(r.get("requests") or r.get("limits") for r in res):
        return "BestEffort"
    for r in res:
        limits, requests = r.get("limits", {}), {**r.get("limits", {}), **r.get("requests", {})}
        if set(limits) < {"cpu", "memory"} or any(requests[k] != limits[k] for k in ("cpu", "memory")):
            return "Burstable"
    return "Guaranteed"


def to_bytes(q: str) -> int:
    m = re.fullmatch(r"(\d+)([KMG]i?)?", q)
    assert m, q
    return int(m.group(1)) * UNITS[m.group(2) or ""]


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))
    print(kl.kubeconform(kl.build(LESSON / "oom")))


@pytest.mark.parametrize("name,expected", [("orders-guaranteed", "Guaranteed"), ("orders-burstable", "Burstable"),
                                           ("orders-besteffort", "BestEffort")])
def test_qos_class_from_resources(name, expected):
    assert qos_class(kl.pod_spec(one(kl.docs(LESSON / "k8s"), "Deployment", name))) == expected


def test_cpu_limit_is_a_quarter_of_each_period():
    c = kl.containers(one(kl.docs(LESSON / "k8s"), "Deployment", "orders-guaranteed"))[0]
    millicores = int(c["resources"]["limits"]["cpu"].rstrip("m"))
    quota_ms_per_100ms = millicores / 1000 * 100
    assert quota_ms_per_100ms == 25.0


def test_burstable_has_no_cpu_limit_so_it_is_never_throttled():
    c = kl.containers(one(kl.docs(LESSON / "k8s"), "Deployment", "orders-burstable"))[0]
    assert "cpu" not in c["resources"]["limits"] and c["resources"]["requests"]["cpu"] == "100m"


def test_memory_hog_allocates_twice_its_limit():
    pod = one(kl.docs(LESSON / "oom"), "Pod", "memory-hog")
    c = pod["spec"]["containers"][0]
    wanted = to_bytes(c["args"][c["args"].index("--vm-bytes") + 1])
    limit = to_bytes(c["resources"]["limits"]["memory"])
    assert wanted / limit >= 1.9
    assert pod["spec"]["restartPolicy"] == "Never"
    assert c["image"] == "polinux/stress:1.0.4"
    assert qos_class(pod["spec"]) == "Guaranteed", "even Guaranteed pods are killed above their memory limit"


def test_every_service_selects_its_deployment():
    docs = kl.docs(LESSON / "k8s")
    for svc in by_kind(docs, "Service"):
        dep = one(docs, "Deployment", svc["metadata"]["name"])
        assert svc["spec"]["selector"].items() <= dep["spec"]["template"]["metadata"]["labels"].items()
