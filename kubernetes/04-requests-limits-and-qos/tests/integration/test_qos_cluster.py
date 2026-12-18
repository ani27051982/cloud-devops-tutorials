"""Lesson 04 integration tests on kind: QoS classes, CPU throttling under /burn, and an OOMKill.

Author: Animesh Kumar Dubey

Throttling is read from the kubelet's cAdvisor metrics through the API server
(`/api/v1/nodes/<node>/proxy/metrics/cadvisor`):
container_cpu_cfs_throttled_periods_total / container_cpu_cfs_periods_total.
"""

import json
import re
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import kubectl, require_cluster, rollout, wait_for

LESSON = Path(__file__).resolve().parents[2]
NAMES = ("orders-guaranteed", "orders-burstable", "orders-besteffort")


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def pod_of(ns: str, name: str) -> dict:
    items = json.loads(kubectl("get", "pods", "-n", ns, "-l", f"app.kubernetes.io/name={name}",
                               "-o", "json").stdout)["items"]
    live = [p for p in items if not p["metadata"].get("deletionTimestamp")]
    assert len(live) == 1, f"expected one {name} pod, found {len(live)}"
    return live[0]


def cfs(ns: str, pod: dict) -> dict:
    """{'periods': n, 'throttled': n} for the orders container, from cAdvisor on the pod's node."""
    raw = kubectl("get", "--raw", f"/api/v1/nodes/{pod['spec']['nodeName']}/proxy/metrics/cadvisor",
                  timeout=60).stdout
    out = {}
    for metric, key in (("container_cpu_cfs_periods_total", "periods"),
                        ("container_cpu_cfs_throttled_periods_total", "throttled")):
        pat = re.compile(rf'^{metric}{{[^}}]*\bcontainer="orders"[^}}]*\bnamespace="{ns}"[^}}]*'
                         rf'\bpod="{pod["metadata"]["name"]}"[^}}]*}} ([0-9.e+]+)', re.M)
        values = [float(v) for v in pat.findall(raw)]
        out[key] = max(values) if values else 0.0
    return out


def test_qos_classes_and_cpu_throttling():
    with kl.lesson_namespace("k04") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        for name in NAMES:
            rollout(ns, f"deployment/{name}")
        classes = {name: pod_of(ns, name)["status"]["qosClass"] for name in NAMES}
        assert classes == {"orders-guaranteed": "Guaranteed", "orders-burstable": "Burstable",
                           "orders-besteffort": "BestEffort"}

        # 4 parallel loops of /burn?ms=200 against each: the guaranteed pod may use 0.25 CPU.
        loads = {name: kl.curl_loop(ns, f"http://{name}/burn?ms=200", seconds=40, loops=4, pause=0.01, max_time=10)
                 for name in ("orders-guaranteed", "orders-burstable")}
        for name, load in loads.items():
            counts = kl.curl_loop_result(ns, load, timeout=200)
            assert counts["200"] > 20, f"{name}: too few burn requests {dict(counts)}"

        g = kl.wait_until(lambda: (m := cfs(ns, pod_of(ns, "orders-guaranteed")))["periods"] > 0 and m,
                          120, "cAdvisor CFS metrics for the guaranteed pod")
        b = cfs(ns, pod_of(ns, "orders-burstable"))
        print(f"guaranteed: {g}, burstable: {b}")
        assert g["throttled"] / g["periods"] > 0.2, f"a 250m limit under 4 busy loops must throttle: {g}"
        assert b["throttled"] == 0, f"no CPU limit means no CFS quota and no throttling: {b}"


def test_memory_over_the_limit_is_oomkilled():
    with kl.lesson_namespace("k04oom") as ns:
        kl.apply_kustomize(ns, LESSON / "oom")
        wait_for(ns, "pod/memory-hog", "jsonpath={.status.phase}=Failed", timeout="180s")
        state = json.loads(kl.jsonpath(ns, "pod/memory-hog", "{.status.containerStatuses[0].state.terminated}"))
        print(f"terminated: {state}")
        assert state["reason"] == "OOMKilled", state
        assert kl.jsonpath(ns, "pod/memory-hog", "{.status.qosClass}") == "Guaranteed"
