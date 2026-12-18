"""Lesson 03 unit tests: probes, rollout strategy and the shutdown budget, read from the manifests.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import k8slesson as kl
from testkit import one

LESSON = Path(__file__).resolve().parents[2]


def deployment(variant: str = "k8s") -> dict:
    return one(kl.docs(LESSON / variant), "Deployment", "orders")


def env(c: dict) -> dict:
    return {e["name"]: int(e["value"]) for e in c["env"]}


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))
    print(kl.kubeconform(kl.build(LESSON / "broken")))


def test_three_probes_on_the_right_endpoints():
    c = kl.containers(deployment())[0]
    assert c["startupProbe"]["httpGet"]["path"] == "/healthz/live"
    assert c["readinessProbe"]["httpGet"]["path"] == "/healthz/ready"
    # Liveness must not depend on readiness (draining, a database): a restart would not fix those.
    assert c["livenessProbe"]["httpGet"]["path"] == "/healthz/live"


def test_startup_probe_allows_more_than_the_startup_delay():
    c = kl.containers(deployment())[0]
    p = c["startupProbe"]
    assert p["periodSeconds"] * p["failureThreshold"] >= 5 * env(c)["STARTUP_DELAY_SECONDS"]


def test_readiness_reacts_within_four_seconds():
    p = kl.containers(deployment())[0]["readinessProbe"]
    assert p["periodSeconds"] * p["failureThreshold"] <= 4


def test_surge_only_rollout_with_a_deadline():
    spec = deployment()["spec"]
    assert spec["strategy"]["rollingUpdate"] == {"maxSurge": 1, "maxUnavailable": 0}
    assert spec["minReadySeconds"] == 2 and spec["progressDeadlineSeconds"] == 120


def test_shutdown_budget_fits_the_grace_period():
    dep = deployment()
    c, spec = kl.containers(dep)[0], kl.pod_spec(dep)
    e = env(c)
    pre_stop = c["lifecycle"]["preStop"]["sleep"]["seconds"]
    budget = pre_stop + e["DRAIN_DELAY_SECONDS"] + e["SHUTDOWN_GRACE_SECONDS"]
    assert (pre_stop, e["DRAIN_DELAY_SECONDS"], e["SHUTDOWN_GRACE_SECONDS"]) == (5, 5, 10)
    assert budget == 20 and budget < spec["terminationGracePeriodSeconds"] == 30


def test_broken_variant_removes_exactly_the_safety_nets():
    good, bad = deployment(), deployment("broken")
    c = kl.containers(bad)[0]
    for key in ("startupProbe", "readinessProbe", "livenessProbe", "lifecycle"):
        assert key not in c
    assert env(c)["DRAIN_DELAY_SECONDS"] == 0
    assert bad["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"] == 1
    assert kl.containers(good)[0]["image"] == c["image"] == "orders:dev"
