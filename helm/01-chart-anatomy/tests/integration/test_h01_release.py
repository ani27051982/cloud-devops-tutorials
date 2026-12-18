"""Integration test for the chart anatomy lesson: install, upgrade, a failed upgrade and a rollback on kind.

Author: Animesh Kumar Dubey

Helm's release history is the point: every install, upgrade and rollback is a
numbered revision stored as a Secret in the release namespace, and a rollback is
a new revision that re-applies an old one.
"""

from pathlib import Path

import helmkit
from testkit import http, kubectl_json, namespace, port_forward, require_cluster, wait_http

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"


def version(ns: str) -> dict:
    with port_forward(ns, "svc/orders", 80) as port:
        wait_http(f"http://127.0.0.1:{port}/healthz/ready", timeout=60)
        return http("GET", f"http://127.0.0.1:{port}/version")[1]


def test_install_upgrade_fail_and_rollback():
    require_cluster()
    with namespace("h01") as ns:
        helmkit.helm("install", "orders", CHART, "-n", ns, "--wait", "--timeout", "5m")
        assert version(ns)["greeting"] == "hello"

        helmkit.helm("upgrade", "orders", CHART, "-n", ns, "--set", "greeting=bonjour", "--wait", "--timeout", "5m")
        assert version(ns)["greeting"] == "bonjour"

        # An image that does not exist: the new pod never gets ready, --wait gives up, revision 3 fails.
        bad = helmkit.helm("upgrade", "orders", CHART, "-n", ns, "--set", "image.tag=does-not-exist",
                           "--wait", "--timeout", "60s", check=False)
        assert bad.returncode != 0
        # maxUnavailable 0: the old pods kept serving the whole time.
        assert version(ns)["greeting"] == "bonjour"

        helmkit.helm("rollback", "orders", "2", "-n", ns, "--wait", "--timeout", "5m")
        assert version(ns)["greeting"] == "bonjour"
        dep = kubectl_json("get", "deploy/orders", "-n", ns)
        assert dep["spec"]["template"]["spec"]["containers"][0]["image"] == "orders:dev"

        hist = helmkit.history("orders", ns)
        assert [h["revision"] for h in hist] == [1, 2, 3, 4]
        assert hist[0]["description"] == "Install complete"
        assert hist[1]["description"] == "Upgrade complete"
        assert "failed" in hist[2]["description"].lower()
        assert hist[2]["status"] in ("failed", "superseded")
        assert hist[3]["description"] == "Rollback to 2"
        assert hist[3]["status"] == "deployed"
        assert [h["status"] for h in hist[:2]] == ["superseded", "superseded"]
        helmkit.helm("uninstall", "orders", "-n", ns, "--wait")
