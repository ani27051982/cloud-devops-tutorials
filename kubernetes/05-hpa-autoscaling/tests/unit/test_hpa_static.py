"""Lesson 05 unit tests: HPA wiring, the pinned metrics-server addon, and the scaling arithmetic.

Author: Animesh Kumar Dubey

``recommend`` and ``limit`` are the HPA controller's formulas (pkg/controller/podautoscaler):
desired = ceil(current * utilization / target), ignored within a 10% tolerance,
then capped by the scale-up policies (selectPolicy Max) and maxReplicas.
"""

import math
import re
from pathlib import Path

import yaml

import k8slesson as kl
from testkit import one

LESSON = Path(__file__).resolve().parents[2]
ADDON = LESSON / "addons" / "metrics-server"


def hpa() -> dict:
    return one(kl.docs(LESSON / "k8s"), "HorizontalPodAutoscaler", "orders")


def recommend(current: int, utilization: float, target: float, tolerance: float = 0.1) -> int:
    ratio = utilization / target
    if abs(ratio - 1.0) <= tolerance:
        return current
    return math.ceil(current * ratio)


def limit(current: int, wanted: int, spec: dict) -> int:
    up = spec["behavior"]["scaleUp"]
    allowed = []
    for p in up["policies"]:
        allowed.append(math.ceil(current * (1 + p["value"] / 100)) if p["type"] == "Percent" else current + p["value"])
    cap = max(allowed) if up["selectPolicy"] == "Max" else min(allowed)
    return max(spec["minReplicas"], min(wanted, cap, spec["maxReplicas"]))


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))
    print(kl.kubeconform(kl.build(LESSON / "load")))


def test_hpa_targets_the_deployment_which_leaves_replicas_to_it():
    docs = kl.docs(LESSON / "k8s")
    dep, h = one(docs, "Deployment", "orders"), hpa()
    assert h["spec"]["scaleTargetRef"] == {"apiVersion": "apps/v1", "kind": "Deployment", "name": "orders"}
    assert "replicas" not in dep["spec"], "a replicas field would fight the HPA on every apply"
    assert kl.containers(dep)[0]["resources"]["requests"]["cpu"] == "100m", "Utilization needs a CPU request"


def test_behavior_is_fast_up_and_damped_down():
    b = hpa()["spec"]["behavior"]
    assert b["scaleUp"]["stabilizationWindowSeconds"] == 0
    assert b["scaleDown"]["stabilizationWindowSeconds"] == 60
    assert {(p["type"], p["value"], p["periodSeconds"]) for p in b["scaleUp"]["policies"]} == {
        ("Percent", 100, 15), ("Pods", 2, 15)}


def test_scale_up_path_under_full_load_is_1_3_5():
    spec = hpa()["spec"]
    target = spec["metrics"][0]["resource"]["target"]["averageUtilization"]
    # Each busy pod is capped by its 500m limit: 500% of its 100m request.
    path, current = [1], 1
    for _ in range(3):
        current = limit(current, recommend(current, 500, target), spec)
        path.append(current)
    assert path == [1, 3, 5, 5]


def test_tolerance_and_scale_down_arithmetic():
    assert recommend(4, 54, 50) == 4      # within 10%: no change
    assert recommend(4, 56, 50) == 5      # 4 * 1.12 = 4.48 -> 5
    assert recommend(5, 10, 50) == 1      # 5 * 0.2 = 1
    down = hpa()["spec"]["behavior"]["scaleDown"]["policies"][0]
    assert (down["type"], down["value"]) == ("Percent", 50)
    path, current = [5], 5
    while current > 1:
        # calculateScaleDownLimitWithBehaviors truncates (the scale-up limit rounds up): half of 5 is 2.
        current = max(int(current * (1 - down["value"] / 100)), recommend(current, 0, 50), hpa()["spec"]["minReplicas"])
        path.append(current)
    assert path == [5, 2, 1], "every 30 s at most"


def test_metrics_server_addon_is_pinned_and_patched_for_kind():
    k = yaml.safe_load((ADDON / "kustomization.yaml").read_text())
    (url,) = k["resources"]
    assert re.fullmatch(r"https://github.com/kubernetes-sigs/metrics-server/releases/download/v\d+\.\d+\.\d+/"
                        r"components.yaml", url), url
    assert "/v0.9.1/" in url
    patch = yaml.safe_load((ADDON / "kind-insecure-tls.yaml").read_text())
    assert {"op": "add", "path": "/spec/template/spec/containers/0/args/-", "value": "--kubelet-insecure-tls"} in patch
    assert k["patches"][0]["target"] == {"kind": "Deployment", "name": "metrics-server", "namespace": "kube-system"}
