"""Lesson 01 integration test on kind: deploy, call through the Service, scale, roll out, roll back.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import apply_text, http, kubectl, port_forward, require_cluster, rollout

K8S = Path(__file__).resolve().parents[2] / "k8s"


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def ready_endpoints(ns: str) -> int:
    slices = json.loads(kubectl("get", "endpointslices", "-n", ns, "-l", "kubernetes.io/service-name=orders",
                                "-o", "json").stdout)["items"]
    return sum(1 for s in slices for e in s.get("endpoints") or [] if e.get("conditions", {}).get("ready"))


def version_via_service(ns: str) -> dict:
    with port_forward(ns, "svc/orders", 80) as port:
        code, body = http("GET", f"http://127.0.0.1:{port}/version")
    assert code == 200, body
    return body


def test_deploy_call_scale_rollout_and_undo():
    with kl.lesson_namespace("k01") as ns:
        text = kl.apply_kustomize(ns, K8S)
        rollout(ns, "deployment/orders")
        kl.wait_until(lambda: ready_endpoints(ns) == 2, 90, "2 ready endpoints")

        # Create an order through the Service (port-forward pins one pod: the store is in memory).
        with port_forward(ns, "svc/orders", 80) as port:
            code, order = http("POST", f"http://127.0.0.1:{port}/orders", {"item": "keyboard", "quantity": 2})
            assert code == 201, order
            code, again = http("GET", f"http://127.0.0.1:{port}/orders/{order['id']}")
            assert (code, again["item"]) == (200, "keyboard")
        assert version_via_service(ns)["version"] == "1.0.0"

        # Scale: a third pod becomes a third endpoint without touching the Service.
        kubectl("scale", "-n", ns, "deployment/orders", "--replicas=3")
        rollout(ns, "deployment/orders")
        kl.wait_until(lambda: ready_endpoints(ns) == 3, 90, "3 ready endpoints after scaling")

        # Release 1.1.0 the GitOps way: apply the changed manifest. Note that it also resets
        # replicas to the 2 written in the file (why HPA users leave replicas out).
        apply_text(ns, text.replace("1.0.0", "1.1.0"))
        rollout(ns, "deployment/orders")
        assert kl.jsonpath(ns, "deployment/orders", "{.spec.replicas}") == "2"
        assert version_via_service(ns)["version"] == "1.1.0"
        history = kubectl("rollout", "history", "-n", ns, "deployment/orders").stdout
        assert "release 1.0.0" in history and "release 1.1.0" in history, history

        # Roll back: the old ReplicaSet is scaled up again and becomes revision 3.
        kubectl("rollout", "undo", "-n", ns, "deployment/orders")
        rollout(ns, "deployment/orders")
        assert version_via_service(ns)["version"] == "1.0.0"
        rs = json.loads(kubectl("get", "replicasets", "-n", ns, "-o", "json").stdout)["items"]
        assert len(rs) == 2, "undo reuses the old ReplicaSet instead of creating a third"
        revision = kl.jsonpath(ns, "deployment/orders", "{.metadata.annotations.deployment\\.kubernetes\\.io/revision}")
        assert revision == "3"
