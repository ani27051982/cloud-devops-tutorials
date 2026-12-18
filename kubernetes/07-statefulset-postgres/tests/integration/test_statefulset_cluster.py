"""Lesson 07 integration test on kind: an order survives the deletion of the database pod.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

import k8slesson as kl
from testkit import http, kubectl, port_forward, require_cluster, rollout, wait_for

LESSON = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def test_data_survives_pod_deletion():
    with kl.lesson_namespace("k07") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        rollout(ns, "statefulset/postgres", timeout="300s")
        rollout(ns, "deployment/orders", timeout="300s")

        wait_for(ns, "pvc/data-postgres-0", "jsonpath={.status.phase}=Bound", timeout="120s")
        volume = kl.jsonpath(ns, "pvc/data-postgres-0", "{.spec.volumeName}")
        old_uid = kl.jsonpath(ns, "pod/postgres-0", "{.metadata.uid}")

        with port_forward(ns, "svc/orders", 80) as port:
            code, version = http("GET", f"http://127.0.0.1:{port}/version")
            assert (code, version["store"]) == (200, "postgres"), version
            code, order = http("POST", f"http://127.0.0.1:{port}/orders", {"item": "durable-widget", "quantity": 3})
            assert code == 201, order

        kubectl("delete", "pod", "postgres-0", "-n", ns, "--wait=true", timeout=180)
        kl.wait_until(lambda: kl.jsonpath(ns, "pod/postgres-0", "{.metadata.uid}") not in ("", old_uid), 120,
                      "the StatefulSet to re-create postgres-0")
        wait_for(ns, "pod/postgres-0", "condition=Ready", timeout="240s")
        assert kl.jsonpath(ns, "pvc/data-postgres-0", "{.spec.volumeName}") == volume, "same claim, same volume"

        # orders turned unready (DB_DOWN) while the database was away; wait until both are back.
        kl.wait_until(lambda: kl.jsonpath(ns, "deployment/orders", "{.status.readyReplicas}") == "2", 180,
                      "both orders pods ready again")
        with port_forward(ns, "svc/orders", 80) as port:
            code, again = kl.wait_until(
                lambda: (r := http("GET", f"http://127.0.0.1:{port}/orders/{order['id']}"))[0] == 200 and r,
                60, "the order to be readable again")
        assert again["item"] == "durable-widget" and again["quantity"] == 3
        restarts = kl.jsonpath(ns, "pod/postgres-0", "{.status.containerStatuses[0].restartCount}")
        assert restarts == "0", "a new pod, not a restarted container"
