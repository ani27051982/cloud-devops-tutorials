"""Integration tests for the progressive-delivery lesson: rolling, canary and blue/green updates of orders:dev on kind.

Author: Animesh Kumar Dubey

Argo Rollouts v1.10.2 is installed once (server-side apply of the lesson's kustomization).
Each test applies its strategy in a fresh namespace, waits for the first version,
changes GREETING (a new pod template, so a new ReplicaSet), and follows the update:

* rolling: Deployment rollout, then `kubectl rollout undo` brings v1 back;
* canary: pauses with exactly 1 new and 4 old pods, is promoted with scripts/promote.sh,
  then passes the timed pause by itself and ends Healthy with 5 new pods;
* blue/green: the preview Service points at the new pods and the active one at the old
  pods until the promote, then the active Service switches.
"""

import subprocess
from collections import Counter
from pathlib import Path

import pytest

import cicdkit
from testkit import apply_text, kubectl, kubectl_json, namespace, require_cluster, rollout

LESSON = Path(__file__).resolve().parents[2]
MANIFESTS = LESSON / "manifests"
PROMOTE = LESSON / "scripts" / "promote.sh"
HASH = "rollouts-pod-template-hash"


@pytest.fixture(scope="module", autouse=True)
def argo_rollouts():
    require_cluster()
    kubectl("apply", "--server-side", "--force-conflicts", "-k", str(LESSON / "argo-rollouts"), timeout=300)
    kubectl("-n", "argo-rollouts", "rollout", "status", "deployment/argo-rollouts", "--timeout=240s", timeout=300)
    kubectl("wait", "--for=condition=Established", "crd/rollouts.argoproj.io", "--timeout=60s")


def manifest(strategy: str, greeting: str = "v1") -> str:
    text = (MANIFESTS / strategy / "orders.yaml").read_text()
    return text.replace("value: v1", f"value: {greeting}")


def ro(ns: str, name: str) -> dict:
    return kubectl_json("-n", ns, "get", "rollout", name)


def phase_is(ns: str, name: str, phase: str):
    def check():
        status = ro(ns, name).get("status", {})
        return status if status.get("phase") == phase else None
    return check


def ready_pods_by_hash(ns: str, app: str) -> Counter:
    pods = kubectl_json("-n", ns, "get", "pods", "-l", f"app={app}")["items"]
    ready = Counter()
    for pod in pods:
        if pod["metadata"].get("deletionTimestamp"):
            continue
        conditions = {c["type"]: c["status"] for c in pod.get("status", {}).get("conditions", [])}
        if conditions.get("Ready") == "True":
            ready[pod["metadata"]["labels"].get(HASH) or pod["metadata"]["labels"].get("pod-template-hash")] += 1
    return ready


def greetings(ns: str, app: str) -> set[str]:
    pods = kubectl_json("-n", ns, "get", "pods", "-l", f"app={app}")["items"]
    return {e["value"] for p in pods if not p["metadata"].get("deletionTimestamp")
            for e in p["spec"]["containers"][0]["env"] if e["name"] == "GREETING"}


def promote(ns: str, name: str) -> str:
    out = subprocess.run([str(PROMOTE), ns, name], text=True, capture_output=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout


def test_rolling_update_and_undo():
    with namespace("c06-rolling") as ns:
        apply_text(ns, manifest("rolling"))
        rollout(ns, "deployment/orders-rolling")
        apply_text(ns, manifest("rolling", "v2"))
        rollout(ns, "deployment/orders-rolling")
        assert sum(ready_pods_by_hash(ns, "orders-rolling").values()) == 5
        cicdkit.wait_until(lambda: greetings(ns, "orders-rolling") == {"v2"}, what="only v2 pods")
        kubectl("-n", ns, "rollout", "undo", "deployment/orders-rolling")
        rollout(ns, "deployment/orders-rolling")
        cicdkit.wait_until(lambda: greetings(ns, "orders-rolling") == {"v1"}, what="v1 back after undo")


def test_canary_with_a_manual_gate():
    name, app = "orders-canary", "orders-canary"
    with namespace("c06-canary") as ns:
        apply_text(ns, manifest("canary"))
        first = cicdkit.wait_until(phase_is(ns, name, "Healthy"), timeout=240, what="first version Healthy")
        stable = first["stableRS"]

        apply_text(ns, manifest("canary", "v2"))
        paused = cicdkit.wait_until(phase_is(ns, name, "Paused"), timeout=240, what="canary paused at the gate")
        assert paused["currentStepIndex"] == 1, "paused at the indefinite pause step"
        canary = paused["currentPodHash"]
        assert canary != stable
        split = cicdkit.wait_until(lambda: (c := ready_pods_by_hash(ns, app)) == Counter({canary: 1, stable: 4}) and c,
                                   timeout=120, what="1 new and 4 old ready pods")
        assert split == Counter({canary: 1, stable: 4})
        assert ro(ns, name)["status"]["stableRS"] == stable, "nothing is promoted before the gate"

        assert "cleared the pause conditions" in promote(ns, name)
        done = cicdkit.wait_until(phase_is(ns, name, "Healthy"), timeout=300, what="canary Healthy after promote")
        assert done["stableRS"] == canary
        assert done["currentStepIndex"] == 4, "all four steps completed"
        cicdkit.wait_until(lambda: ready_pods_by_hash(ns, app) == Counter({canary: 5}), timeout=180,
                           what="5 new pods and no old ones")
        assert greetings(ns, app) == {"v2"}


def test_blue_green_switch():
    name, app = "orders-bluegreen", "orders-bluegreen"

    def selector(service: str) -> str | None:
        return kubectl_json("-n", ns, "get", "service", service)["spec"]["selector"].get(HASH)

    with namespace("c06-bluegreen") as ns:
        apply_text(ns, manifest("bluegreen"))
        blue = cicdkit.wait_until(phase_is(ns, name, "Healthy"), timeout=240, what="blue Healthy")["stableRS"]
        assert selector("orders-active") == blue

        apply_text(ns, manifest("bluegreen", "v2"))
        paused = cicdkit.wait_until(phase_is(ns, name, "Paused"), timeout=240, what="green waiting for promotion")
        green = paused["currentPodHash"]
        assert green != blue
        cicdkit.wait_until(lambda: ready_pods_by_hash(ns, app)[green] == 3, timeout=120, what="3 green pods ready")
        assert selector("orders-preview") == green
        assert selector("orders-active") == blue, "users still reach blue"

        assert "cleared the pause conditions" in promote(ns, name)
        done = cicdkit.wait_until(phase_is(ns, name, "Healthy"), timeout=240, what="Healthy after the switch")
        assert done["stableRS"] == green
        assert selector("orders-active") == green
