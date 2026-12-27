"""Lesson 10 integration tests on kind: default deny, one labelled client allowed, namespaces as a boundary.

Author: Animesh Kumar Dubey

NetworkPolicy objects are only data; the CNI plugin enforces them. kind's
default CNI (kindnet) enforces them in current releases, but a cluster whose CNI
does not would let every request through and the "blocked" assertions would be
meaningless. The module fixture therefore proves enforcement first; if a deny-all
policy changes nothing it skips on a laptop and fails in CI, where the cluster is
known to enforce policies.

Egress is checked from a pod that is already running. A CNI applies a pod's egress
rules shortly after the pod gets its IP, so a request sent in a new pod's first
moments can still get out; a throwaway probe that sends one request at start would
measure that window and not the policy.
"""

import contextlib
import uuid
from pathlib import Path
from typing import Iterator

import pytest

import k8slesson as kl
from testkit import IN_CI, kubectl, require_cluster, rollout, wait_for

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


@contextlib.contextmanager
def client_pod(ns: str, labels: dict) -> Iterator[str]:
    """A curl pod that stays up, so requests can be sent long after its policies are in force."""
    name = f"client-{uuid.uuid4().hex[:6]}"
    lab = ",".join(f"{k}={v}" for k, v in {"app.kubernetes.io/name": "client", **labels}.items())
    kubectl("run", name, "-n", ns, f"--image={kl.CURL_IMAGE}", "--image-pull-policy=IfNotPresent", "--restart=Never",
            f"--labels={lab}", "--command", "--", "sleep", "600")
    try:
        wait_for(ns, f"pod/{name}", "condition=Ready", timeout="120s")
        yield name
    finally:
        kubectl("delete", "pod", "-n", ns, name, "--wait=false", "--grace-period=1", check=False)


def request_from(ns: str, pod: str, url: str) -> tuple[str, int]:
    """One request from a running pod; (HTTP code, curl exit code) as in ``kl.http_probe``."""
    script = f'code=$(curl -s -o /dev/null -m 3 -w "%{{http_code}}" "{url}"); echo "$code $?"'
    code, rc = kubectl("exec", "-n", ns, pod, "--", "sh", "-c", script, timeout=60).stdout.split()
    return code, int(rc)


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
            msg = ("NetworkPolicy is NOT enforced by this cluster's CNI: orders stayed reachable for 45 s "
                   "under a deny-all ingress policy, so allow/deny results would prove nothing. "
                   "Use a CNI that enforces policies (kindnet in kind v0.24+ on a kernel with CONFIG_NFT_QUEUE, "
                   "Calico, Cilium).")
            if IN_CI:
                pytest.fail(msg)
            pytest.skip(msg)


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
        # Egress: the policies allow clients to reach orders in their own namespace only, and every other pod
        # nothing but DNS. Same Service, same moment, no answer from inside, 200 from the namespace next door.
        for labels, who in ((CLIENT, "a labelled client"), ({}, "an unlabelled pod")):
            with client_pod(ns, labels) as pod:
                kl.wait_until(lambda: blocked(request_from(ns, pod, there)), 60,
                              f"egress policy to stop {who} from reaching orders in {other}", interval=1)
                for _ in range(3):  # and it stays blocked
                    result = request_from(ns, pod, there)
                    assert blocked(result), f"{who} reached orders in {other} again (egress): {result}"
                if labels:
                    assert request_from(ns, pod, here) == ("200", 0), "the allowed connection must keep working"
        assert kl.http_probe(other, there) == ("200", 0), "orders next door must still answer callers without policies"
