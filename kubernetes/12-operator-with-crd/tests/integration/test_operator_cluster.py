"""Lesson 12 integration test on kind: build and run the operator, then drive one OrderService through its life.

Author: Animesh Kumar Dubey

The module fixture builds orders-operator:dev, loads it into kind, installs the
CRD and the operator, and removes both afterwards. The test checks what only a
real cluster can show: owner references and garbage collection, the scale
subresource, CRD validation by the API server, and drift being reverted by
the running controller.
"""

import contextlib
import json
from pathlib import Path
from typing import Iterator

import pytest

import k8slesson as kl
from testkit import apply_text, docker_build, http, kind_load, kubectl, port_forward, require_cluster, rollout

LESSON = Path(__file__).resolve().parents[2]
OPERATOR_NS = "orders-operator"
IMAGE = "orders-operator:dev"


def operator_logs() -> str:
    out = kubectl("logs", "-n", OPERATOR_NS, "deployment/orders-operator", "--tail=80", check=False, timeout=60)
    return out.stdout + out.stderr


@contextlib.contextmanager
def namespace_with_operator_logs(prefix: str) -> Iterator[str]:
    """kl.lesson_namespace, plus the operator's log when the test fails."""
    try:
        with kl.lesson_namespace(prefix) as ns:
            yield ns
    except AssertionError as e:
        raise AssertionError(f"{e}\n\n===== operator log =====\n{operator_logs()}") from e


@pytest.fixture(scope="module")
def operator():
    require_cluster()
    docker_build(IMAGE, LESSON / "operator")
    kind_load(IMAGE)
    crd_text = kl.build(LESSON / "config" / "crd")
    operator_text = kl.build(LESSON / "config" / "operator")
    kubectl("apply", "-f", "-", input=crd_text)
    kubectl("wait", "--for=condition=Established", "crd/orderservices.cdt.example.com", "--timeout=120s")
    apply_text(OPERATOR_NS, operator_text)
    try:
        rollout(OPERATOR_NS, "deployment/orders-operator", timeout="180s")
    except AssertionError as e:
        raise AssertionError(f"{e}\n\n===== state =====\n{kl.dump_state(OPERATOR_NS)}") from e
    yield
    kubectl("delete", "-f", "-", "--ignore-not-found", "--wait=false", input=operator_text, check=False)
    kubectl("delete", "-f", "-", "--ignore-not-found", "--wait=false", input=crd_text, check=False)


def deployment(ns: str) -> dict:
    return json.loads(kubectl("get", "deployment", "orders", "-n", ns, "-o", "json").stdout)


def replicas(ns: str) -> int:
    return deployment(ns)["spec"]["replicas"]


def cr_status(ns: str) -> tuple[str, str]:
    ready = kl.jsonpath(ns, "orderservice/orders", "{.status.readyReplicas}")
    available = kl.jsonpath(ns, "orderservice/orders", '{.status.conditions[?(@.type=="Available")].status}')
    return ready, available


def gone(ns: str, what: str) -> bool:
    out = kubectl("get", what, "-n", ns, check=False, timeout=60)
    return out.returncode != 0 and "NotFound" in out.stderr


def test_orderservice_lifecycle(operator):
    with namespace_with_operator_logs("k12") as ns:
        kl.apply_kustomize(ns, LESSON / "config" / "samples")

        # 1. The operator creates the Deployment and Service, owned by the OrderService.
        kl.wait_until(lambda: kubectl("get", "deployment", "orders", "-n", ns, check=False).returncode == 0,
                      120, "the operator to create deployment/orders")
        owner = next(r for r in deployment(ns)["metadata"]["ownerReferences"] if r.get("controller"))
        assert (owner["kind"], owner["name"], owner["apiVersion"]) == ("OrderService", "orders", "cdt.example.com/v1alpha1")
        svc = json.loads(kubectl("get", "service", "orders", "-n", ns, "-o", "json").stdout)
        assert svc["metadata"]["ownerReferences"][0]["kind"] == "OrderService"
        rollout(ns, "deployment/orders")
        kl.wait_until(lambda: cr_status(ns) == ("2", "True"), 120, "status.readyReplicas 2 and Available=True")

        # 2. The greeting from the spec reaches the running app through the operator's Service.
        with port_forward(ns, "svc/orders", 80) as port:
            code, body = http("GET", f"http://127.0.0.1:{port}/version")
        assert code == 200 and body["greeting"] == "hello from the operator", body

        # 3. A spec change is reconciled, and status follows the pods.
        kubectl("patch", "orderservice", "orders", "-n", ns, "--type=merge", "-p", '{"spec": {"replicas": 3}}')
        kl.wait_until(lambda: replicas(ns) == 3, 60, "deployment replicas 3 after patching the OrderService")
        kl.wait_until(lambda: cr_status(ns) == ("3", "True"), 180, "status.readyReplicas 3")

        # 4. The scale subresource: kubectl scale works on the custom resource.
        kubectl("scale", "orderservice/orders", "-n", ns, "--replicas=1")
        kl.wait_until(lambda: replicas(ns) == 1, 60, "deployment replicas 1 after kubectl scale orderservice")

        # 5. Drift: a manual change to the owned Deployment is reverted.
        kubectl("scale", "deployment/orders", "-n", ns, "--replicas=4")
        kl.wait_until(lambda: replicas(ns) == 1, 60, "the operator to revert the manual scale to 1")

        # 6. The API server enforces the CRD schema.
        bad = kubectl("patch", "orderservice", "orders", "-n", ns, "--type=merge", "-p", '{"spec": {"replicas": 11}}',
                      check=False)
        assert bad.returncode != 0 and "less than or equal to 10" in bad.stderr, bad.stderr

        # 7. Deleting the OrderService garbage-collects what it owns.
        kubectl("delete", "orderservice", "orders", "-n", ns, "--timeout=120s", timeout=180)
        kl.wait_until(lambda: gone(ns, "deployment/orders") and gone(ns, "service/orders"), 120,
                      "the garbage collector to delete the owned Deployment and Service")
