"""Lesson 05 integration test on kind: metrics-server, then CPU load makes the HPA add pods.

Author: Animesh Kumar Dubey

Timing on a GitHub runner: metrics-server needs 30-90 s for its first scrape, the
HPA reads metrics every 15 s, and a new pod needs about 10 s to be ready. The test
allows 3 minutes for metrics and 7 minutes for the scale-up.
"""

import json
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import apply_text, kubectl, require_cluster, rollout

LESSON = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def metrics_server():
    require_cluster()
    apply_text("kube-system", kl.build(LESSON / "addons" / "metrics-server"))
    rollout("kube-system", "deployment/metrics-server", timeout="240s")
    kl.wait_until(lambda: json.loads(kubectl("get", "--raw", "/apis/metrics.k8s.io/v1beta1/nodes",
                                             check=False).stdout or "{}").get("items"),
                  240, "node metrics from metrics-server", interval=5)


def hpa_status(ns: str) -> dict:
    return json.loads(kubectl("get", "hpa", "orders", "-n", ns, "-o", "json").stdout)["status"]


def test_cpu_load_scales_the_deployment_up():
    with kl.lesson_namespace("k05") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        rollout(ns, "deployment/orders")
        # The HPA must see a metric before load starts (ScalingActive=True, a current value).
        kl.wait_until(lambda: (hpa_status(ns).get("currentMetrics") or [{}])[0]
                      .get("resource", {}).get("current", {}).get("averageUtilization") is not None,
                      240, "the HPA's first CPU reading", interval=5)
        assert kl.jsonpath(ns, "deployment/orders", "{.spec.replicas}") == "1"

        kl.apply_kustomize(ns, LESSON / "load")
        rollout(ns, "deployment/load")
        seen = []

        def scaled():
            s = hpa_status(ns)
            seen.append((s.get("currentReplicas"), s.get("desiredReplicas")))
            return int(kl.jsonpath(ns, "deployment/orders", "{.spec.replicas}")) >= 3

        kl.wait_until(scaled, 420, "the HPA to scale orders to at least 3 replicas", interval=10)
        print(f"(current, desired) replicas over time: {seen}")
        rollout(ns, "deployment/orders", timeout="240s")
        assert int(kl.jsonpath(ns, "deployment/orders", "{.status.readyReplicas}")) >= 3
        assert max(d or 0 for _, d in seen) <= 5, "maxReplicas is 5"
        events = kubectl("get", "events", "-n", ns, "--field-selector", "involvedObject.kind=HorizontalPodAutoscaler",
                         check=False).stdout
        assert "SuccessfulRescale" in events, events

        kubectl("delete", "deployment", "load", "-n", ns)
