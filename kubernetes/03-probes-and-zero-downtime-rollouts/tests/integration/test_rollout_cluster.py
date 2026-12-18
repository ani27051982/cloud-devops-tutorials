"""Lesson 03 integration tests on kind: zero failed requests during a rollout, and the broken variant.

Author: Animesh Kumar Dubey

A load pod inside the cluster runs 3 curl loops against http://orders/version
(about 50 requests per second through the Service) while `kubectl rollout
restart` replaces all 3 pods. Every request is counted by status code; 000 means
the connection was refused or timed out.
"""

import time
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import kubectl, require_cluster, rollout

LESSON = Path(__file__).resolve().parents[2]
URL = "http://orders/version"


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def rollout_under_load(ns: str, seconds: int) -> dict:
    load = kl.curl_loop(ns, URL, seconds=seconds, loops=3)
    time.sleep(8)  # steady state first
    kubectl("rollout", "restart", "-n", ns, "deployment/orders")
    rollout(ns, "deployment/orders", timeout="240s")
    counts = kl.curl_loop_result(ns, load, timeout=seconds + 120)
    print(f"status codes during the rollout: {dict(counts)}")
    return counts


def test_rollout_with_probes_and_drain_loses_nothing():
    with kl.lesson_namespace("k03") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        rollout(ns, "deployment/orders", timeout="240s")
        counts = rollout_under_load(ns, seconds=90)
        failed = sum(n for code, n in counts.items() if code != "200")
        assert counts["200"] > 1000, f"too few requests to prove anything: {dict(counts)}"
        assert failed == 0, f"{failed} failed requests during the rollout: {dict(counts)}"
        # every pod was replaced and is ready
        assert kl.jsonpath(ns, "deployment/orders", "{.status.updatedReplicas}/{.status.readyReplicas}") == "3/3"


def test_rollout_without_them_drops_requests():
    with kl.lesson_namespace("k03b") as ns:
        kl.apply_kustomize(ns, LESSON / "broken")
        rollout(ns, "deployment/orders", timeout="240s")
        seen = []
        for _ in range(3):  # endpoint propagation is a race; it shows up in the first try almost always
            counts = rollout_under_load(ns, seconds=60)
            seen.append(dict(counts))
            if any(code != "200" for code in counts):
                break
        failed = sum(n for c in seen for code, n in c.items() if code != "200")
        assert failed > 0, f"expected refused connections without readiness and drain, got {seen}"
