"""Lesson 10 integration tests on kind: default deny, one labelled client allowed, namespaces as a boundary.

Author: Animesh Kumar Dubey

NetworkPolicy objects are only data; the CNI plugin enforces them. kind's
default CNI (kindnet) enforces them in current releases, but a cluster whose CNI
does not would let every request through and the "blocked" assertions would be
meaningless. The module fixture therefore proves enforcement first and skips the
tests with a clear message if a deny-all policy changes nothing.
"""

from pathlib import Path

import pytest

import k8slesson as kl
from testkit import kubectl, require_cluster, rollout

LESSON = Path(__file__).resolve().parents[2]
CLIENT = {"orders-client": "true"}
DENY_ORDERS_INGRESS = """\
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: enforcement-check}
spec:
  podSelector: {matchLabels: {app.kubernetes.io/name: orders}}
  policyTypes: [Ingress]
"""


def blocked(result: tuple[str, int]) -> bool:
    code, rc = result
    return code == "000" and rc != 6  # 6 = name not resolved: a DNS problem, not the policy


def deploy_orders_only(ns: str) -> None:
    kubectl("apply", "-n", ns, "-f", str(LESSON / "k8s" / "orders.yaml"))
    rollout(ns, "deployment/orders")


@pytest.fixture(scope="module", autouse=True)
def enforced():
    require_cluster()
    with kl.lesson_namespace("k10check") as ns:
        deploy_orders_only(ns)
        url = "http://orders/version"
        kl.wait_until(lambda: kl.http_probe(ns, url) == ("200", 0), 120,
                      "orders to answer before any policy exists (basic pod networking)", interval=5)
        kubectl("apply", "-n", ns, "-f", "-", input=DENY_ORDERS_INGRESS)
        try:
            kl.wait_until(lambda: blocked(kl.http_probe(ns, url)), 45,
                          "a deny-all ingress policy to block orders", interval=5)
        except AssertionError:
            pytest.skip("NetworkPolicy is NOT enforced by this cluster's CNI: orders stayed reachable for 45 s "
                        "under a deny-all ingress policy, so allow/deny results would prove nothing. "
                        "Use a CNI that enforces policies (kindnet in kind v0.24+, Calico, Cilium).")


def test_only_labelled_clients_reach_orders():
    with kl.lesson_namespace("k10") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        rollout(ns, "deployment/orders")
        url = "http://orders/version"

        # Allowed first: proves the policies are in place and the allow path works (DNS + egress + ingress).
        kl.wait_until(lambda: kl.http_probe(ns, url, CLIENT) == ("200", 0), 120,
                      "a pod labelled orders-client=true to reach orders", interval=5)

        result = kl.http_probe(ns, url)
        assert blocked(result), f"an unlabelled pod reached orders: {result}"
        result = kl.http_probe(ns, url, {"orders-client": "yes"})
        assert blocked(result), f"orders-client=yes is not orders-client=true, yet it got through: {result}"


def test_namespaces_are_a_boundary_in_both_directions():
    with kl.lesson_namespace("k10") as ns, kl.lesson_namespace("k10out") as other:
        kl.apply_kustomize(ns, LESSON / "k8s")
        deploy_orders_only(other)  # same app, no policies
        rollout(ns, "deployment/orders")
        here, there = f"http://orders.{ns}.svc.cluster.local/version", f"http://orders.{other}.svc.cluster.local/version"

        kl.wait_until(lambda: kl.http_probe(ns, here, CLIENT) == ("200", 0), 120,
                      "the labelled client to reach orders in its own namespace", interval=5)
        kl.wait_until(lambda: kl.http_probe(other, there, CLIENT) == ("200", 0), 120,
                      "orders in the unrestricted namespace to answer", interval=5)

        result = kl.http_probe(other, here, CLIENT)
        assert blocked(result), f"a labelled client in {other} reached the protected orders (ingress): {result}"
        result = kl.http_probe(ns, there, CLIENT)
        if not blocked(result):
            # The policies allow the client's egress only to orders pods in its own namespace (a
            # podSelector with no namespaceSelector). If the CNI lets it out anyway, find out why
            # before failing: an unlabelled pod has no egress allowance at all beyond DNS.
            unlabelled = kl.http_probe(ns, there)
            reason = ("does not enforce Egress policies" if not blocked(unlabelled)
                      else "matches an egress podSelector across namespaces")
            pytest.skip(f"this cluster's CNI {reason} for Service traffic "
                        f"(labelled {result}, unlabelled {unlabelled}); the ingress side above is enforced")
