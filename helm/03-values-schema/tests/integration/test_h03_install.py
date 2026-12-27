"""Integration test for the values-schema lesson: invalid values never reach the cluster.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import helmkit
from testkit import kubectl, namespace, require_cluster

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"
CASES = LESSON / "cases"


def test_bad_install_creates_nothing_and_bad_upgrade_keeps_the_release():
    require_cluster()
    with namespace("h03") as ns:
        bad = helmkit.helm("install", "orders", CHART, "-n", ns, "-f", CASES / "bad" / "typo-replicas.yaml",
                           "--wait", check=False)
        assert bad.returncode != 0 and "additional properties 'replicas' not allowed" in bad.stderr
        # Helm 4 lists every status by default, so a failed or pending release would show up here too.
        assert helmkit.helm("list", "-n", ns, "-q").stdout.strip() == ""
        assert kubectl("get", "deploy,svc,secret", "-n", ns, "-o", "name").stdout.strip() == ""

        helmkit.helm("install", "orders", CHART, "-n", ns, "-f", CASES / "good" / "dev.yaml", "--wait", "--timeout", "5m")
        bad = helmkit.helm("upgrade", "orders", CHART, "-n", ns, "-f", CASES / "bad" / "prod-rules.yaml", check=False)
        assert bad.returncode != 0
        hist = helmkit.history("orders", ns)
        assert [(h["revision"], h["status"]) for h in hist] == [(1, "deployed")], "a rejected upgrade is not a revision"
        helmkit.helm("uninstall", "orders", "-n", ns, "--wait")
