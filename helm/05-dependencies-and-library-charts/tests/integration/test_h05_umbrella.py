"""Integration test for the dependencies lesson: install the umbrella on kind, then switch the worker off.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import helmkit
from testkit import http, kubectl, namespace, port_forward, require_cluster, wait_http

LESSON = Path(__file__).resolve().parents[2]


def test_umbrella_install_and_condition_upgrade(tmp_path):
    require_cluster()
    root = helmkit.build_tree(LESSON / "charts", tmp_path, ["orders-api", "orders-worker", "platform"])
    with namespace("h05") as ns:
        out = helmkit.helm("install", "shop", root / "platform", "-n", ns, "--wait", "--timeout", "5m").stdout
        assert "Enabled subcharts: orders-api-0.1.0 orders-worker-0.1.0" in out
        deploys = kubectl("get", "deploy", "-n", ns, "-o", "name").stdout.split()
        assert sorted(deploys) == ["deployment.apps/shop-orders-api", "deployment.apps/shop-orders-worker"]
        with port_forward(ns, "svc/shop-orders-api", 80) as port:
            wait_http(f"http://127.0.0.1:{port}/healthz/ready", timeout=60)
            assert http("GET", f"http://127.0.0.1:{port}/version")[1]["greeting"] == "hello from the api"

        helmkit.helm("upgrade", "shop", root / "platform", "-n", ns, "--reuse-values",
                     "--set", "orders-worker.enabled=false", "--wait", "--timeout", "5m")
        deploys = kubectl("get", "deploy", "-n", ns, "-o", "name").stdout.split()
        assert deploys == ["deployment.apps/shop-orders-api"], "disabling a subchart deletes its objects"
        helmkit.helm("uninstall", "shop", "-n", ns, "--wait")
