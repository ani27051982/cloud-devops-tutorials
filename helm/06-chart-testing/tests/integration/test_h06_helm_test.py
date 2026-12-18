"""Integration test for the chart-testing lesson: `helm test` passes on a good release and fails on a wrong expectation.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import helmkit
from testkit import kubectl_json, namespace, require_cluster

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "charts" / "orders"


def test_helm_test_hook():
    require_cluster()
    with namespace("h06") as ns:
        helmkit.helm("install", "orders", CHART, "-n", ns, "--set", "greeting=bonjour", "--wait", "--timeout", "5m")
        ok = helmkit.helm("test", "orders", "-n", ns, "--logs", "--timeout", "3m")
        assert "Phase:          Succeeded" in ok.stdout or "Succeeded" in ok.stdout
        assert "helm test passed" in ok.stdout
        assert '"greeting":"bonjour"' in ok.stdout

        helmkit.helm("upgrade", "orders", CHART, "-n", ns, "--reuse-values", "--set", "tests.expectedGreeting=hola",
                     "--wait", "--timeout", "5m")
        bad = helmkit.helm("test", "orders", "-n", ns, "--logs", "--timeout", "3m", check=False)
        assert bad.returncode != 0
        assert "expected greeting hola" in bad.stdout + bad.stderr
        pod = kubectl_json("get", "pod/orders-test-connection", "-n", ns)
        assert pod["status"]["phase"] == "Failed", "before-hook-creation keeps the failed pod for inspection"
        helmkit.helm("uninstall", "orders", "-n", ns, "--wait")
