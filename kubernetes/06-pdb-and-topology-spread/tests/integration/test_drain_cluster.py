"""Lesson 06 integration test on kind: pods span both zones, and a zone drain is held by the PDB.

Author: Animesh Kumar Dubey

The drain is limited to this lesson's pods (`--pod-selector`), but it still
cordons the whole zone-a worker, so the node is always uncordoned in `finally`.
"""

import collections
import json
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import kubectl, require_cluster, rollout

LESSON = Path(__file__).resolve().parents[2]
SELECTOR = "app.kubernetes.io/name=orders,app.kubernetes.io/instance=pdb-demo"


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def zone_of() -> dict:
    nodes = json.loads(kubectl("get", "nodes", "-o", "json").stdout)["items"]
    return {n["metadata"]["name"]: n["metadata"]["labels"].get("topology.kubernetes.io/zone") for n in nodes}


def pods(ns: str) -> list[dict]:
    items = json.loads(kubectl("get", "pods", "-n", ns, "-l", SELECTOR, "-o", "json").stdout)["items"]
    return [p for p in items if not p["metadata"].get("deletionTimestamp")]


def zones_of_pods(ns: str) -> collections.Counter:
    zones = zone_of()
    return collections.Counter(zones.get(p["spec"].get("nodeName")) for p in pods(ns) if p["spec"].get("nodeName"))


def pdb(ns: str) -> dict:
    return json.loads(kubectl("get", "pdb", "orders", "-n", ns, "-o", "json").stdout)["status"]


def test_spread_over_zones_and_drain_blocked_by_pdb():
    with kl.lesson_namespace("k06") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        rollout(ns, "deployment/orders")
        spread = zones_of_pods(ns)
        assert spread == {"zone-a": 2, "zone-b": 2}, f"expected 2 pods per zone, got {dict(spread)}"
        kl.wait_until(lambda: pdb(ns).get("disruptionsAllowed") == 1, 60, "the PDB to allow 1 disruption")

        node = next(n for n, z in zone_of().items() if z == "zone-a")
        try:
            drain = kubectl("drain", node, "--ignore-daemonsets", "--delete-emptydir-data",
                            f"--pod-selector={SELECTOR}", "--timeout=45s", check=False, timeout=120)
            out = drain.stdout + drain.stderr
            print(out)
            assert drain.returncode != 0, "the drain should not finish: the PDB must hold the second pod"
            assert "disruption budget" in out, out

            pending = [p for p in pods(ns) if p["status"]["phase"] == "Pending"]
            assert len(pending) == 1, f"the evicted pod's replacement must be Pending, got {len(pending)}"
            reason = kubectl("get", "events", "-n", ns, "--field-selector",
                             f"involvedObject.name={pending[0]['metadata']['name']},reason=FailedScheduling",
                             check=False).stdout
            print(reason)
            assert zones_of_pods(ns) == {"zone-a": 1, "zone-b": 2}
            assert pdb(ns)["disruptionsAllowed"] == 0
        finally:
            kubectl("uncordon", node, check=False)

        # Back to normal: the Pending pod lands in zone-a again.
        kl.wait_until(lambda: zones_of_pods(ns) == {"zone-a": 2, "zone-b": 2}, 120, "2 pods per zone again")
        rollout(ns, "deployment/orders")
        kl.wait_until(lambda: pdb(ns).get("disruptionsAllowed") == 1, 60, "the PDB to allow 1 disruption again")
