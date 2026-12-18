"""Integration test for the templates-and-helpers lesson: a config change rolls the pods, a scale does not.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import helmkit
from testkit import http, kubectl_json, namespace, port_forward, require_cluster, wait_http

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"
SELECTOR = "app.kubernetes.io/instance=shop"


def pods(ns: str) -> set[str]:
    items = kubectl_json("get", "pods", "-n", ns, "-l", SELECTOR)["items"]
    return {p["metadata"]["name"] for p in items if not p["metadata"].get("deletionTimestamp")}


def greeting(ns: str) -> str:
    with port_forward(ns, "svc/shop-orders", 80) as port:
        wait_http(f"http://127.0.0.1:{port}/healthz/ready", timeout=60)
        return http("GET", f"http://127.0.0.1:{port}/version")[1]["greeting"]


def upgrade(ns: str, *sets: str) -> None:
    args = ["upgrade", "shop", CHART, "-n", ns, "--reuse-values", "--wait", "--timeout", "5m"]
    for s in sets:
        args += ["--set", s]
    helmkit.helm(*args)


def test_config_change_rolls_pods_and_scaling_does_not():
    require_cluster()
    with namespace("h02") as ns:
        helmkit.helm("install", "shop", CHART, "-n", ns, "--wait", "--timeout", "5m")
        assert greeting(ns) == "hello from shop"
        first = pods(ns)
        assert len(first) == 2

        upgrade(ns, "replicaCount=3")
        after_scale = pods(ns)
        assert first < after_scale, "scaling must keep the existing pods (same checksum, same template)"

        upgrade(ns, "config.greeting=hello again")
        after_config = pods(ns)
        assert len(after_config) == 3
        assert not (after_config & after_scale), "a config change must replace every pod"
        assert greeting(ns) == "hello again"
        helmkit.helm("uninstall", "shop", "-n", ns, "--wait")
