"""Lesson 02 integration tests on kind: a changed GREETING rolls the pods; a plain ConfigMap does not.

Author: Animesh Kumar Dubey
"""

import json
import time
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import http, kubectl, port_forward, require_cluster, rollout

LESSON = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def greeting(ns: str, svc: str) -> str:
    with port_forward(ns, f"svc/{svc}", 80) as port:
        code, body = http("GET", f"http://127.0.0.1:{port}/version")
    assert code == 200, body
    return body["greeting"]


def pods(ns: str, selector: str) -> dict:
    items = json.loads(kubectl("get", "pods", "-n", ns, "-l", selector, "-o", "json").stdout)["items"]
    return {p["metadata"]["uid"]: p for p in items if not p["metadata"].get("deletionTimestamp")}


def configmap_ref(ns: str) -> str:
    return kl.jsonpath(ns, "deployment/orders", "{.spec.template.spec.containers[0].envFrom[0].configMapRef.name}")


def test_generated_configmap_change_rolls_the_pods(tmp_path):
    with kl.lesson_namespace("k02") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        rollout(ns, "deployment/orders")
        assert greeting(ns, "orders") == "hello"
        old_ref, old_pods = configmap_ref(ns), set(pods(ns, "app.kubernetes.io/name=orders"))

        # The files and the token, as the sidecar sees them (it prints the token's size only).
        pod = next(iter(old_pods))
        name = pods(ns, "app.kubernetes.io/name=orders")[pod]["metadata"]["name"]
        logs = kl.wait_until(lambda: (out := kubectl("logs", "-n", ns, name, "-c", "config-reader").stdout)
                             and "token-bytes" in out and out, 60, "config-reader output")
        assert '"maxItemsPerOrder": 50' in logs
        assert "token-bytes=27" in logs and "dev-only-token" not in logs

        # Immutable: the API server refuses an in-place edit.
        edit = kubectl("patch", "configmap", old_ref, "-n", ns, "--type=merge", "-p", '{"data":{"GREETING":"x"}}',
                       check=False)
        assert edit.returncode != 0 and "immutable" in (edit.stderr + edit.stdout), edit.stderr

        # Change one value in Git and re-apply: new name, new template, new pods.
        copy = kl.copy_lesson_dir(LESSON / "k8s", tmp_path / "k8s")
        env = copy / "config" / "orders.env"
        env.write_text(env.read_text().replace("GREETING=hello", "GREETING=hola"))
        kl.apply_kustomize(ns, copy)
        rollout(ns, "deployment/orders")
        new_ref = configmap_ref(ns)
        assert new_ref != old_ref and new_ref.startswith("orders-env-")
        kl.wait_until(lambda: not (set(pods(ns, "app.kubernetes.io/name=orders")) & old_pods), 120,
                      "every old pod to be replaced")
        assert greeting(ns, "orders") == "hola"
        # The old ConfigMap is still there for the old ReplicaSet: `rollout undo` keeps working.
        kubectl("get", "configmap", old_ref, "-n", ns)
        kubectl("rollout", "undo", "-n", ns, "deployment/orders")
        rollout(ns, "deployment/orders")
        assert configmap_ref(ns) == old_ref
        assert greeting(ns, "orders") == "hello"


def test_plain_configmap_edit_changes_nothing_until_restart():
    with kl.lesson_namespace("k02b") as ns:
        kl.apply_kustomize(ns, LESSON / "broken")
        rollout(ns, "deployment/orders-plain")
        # A Service only for this test: the broken variant ships none.
        kubectl("expose", "deployment/orders-plain", "-n", ns, "--port=80", "--target-port=http")
        assert greeting(ns, "orders-plain") == "hello"
        before = set(pods(ns, "app.kubernetes.io/name=orders-plain"))

        kubectl("patch", "configmap", "orders-plain", "-n", ns, "--type=merge", "-p", '{"data":{"GREETING":"hola"}}')
        time.sleep(20)  # longer than any sync period: still nothing happens
        assert set(pods(ns, "app.kubernetes.io/name=orders-plain")) == before
        assert greeting(ns, "orders-plain") == "hello", "env is read once, at container start"

        kubectl("rollout", "restart", "-n", ns, "deployment/orders-plain")
        rollout(ns, "deployment/orders-plain")
        kl.wait_until(lambda: not (set(pods(ns, "app.kubernetes.io/name=orders-plain")) & before), 120,
                      "the old pod to be replaced")
        assert greeting(ns, "orders-plain") == "hola"
