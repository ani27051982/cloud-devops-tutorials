#!/usr/bin/env python3
"""Lists what each canary step of an Argo Rollout does: the weight, the pods on each version, and who moves it on.

Author: Animesh Kumar Dubey

Without a traffic router, Argo Rollouts approximates a weight with the closest pod
counts behind one Service (see pod_counts). The lesson picks 5 replicas and weights
20 and 60 so every step is exact (1/4, 3/2).
The first rollout of a new Rollout skips the steps and goes straight to 100%.

    canary_plan.py manifests/canary/orders.yaml
"""

from __future__ import annotations

import json
import re
import sys
from fractions import Fraction
from pathlib import Path

import yaml


def seconds(duration: str | int) -> int:
    if isinstance(duration, int):
        return duration
    m = re.fullmatch(r"(\d+)([smh]?)", str(duration))
    if not m:
        raise ValueError(f"unsupported pause duration {duration!r}")
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


def surge_pods(value: str | int | None, replicas: int) -> int:
    """maxSurge as a number of pods: a percentage is rounded up; 25% is the default for Deployments and Rollouts."""
    text = "25%" if value is None else str(value)
    return -(-replicas * int(text[:-1]) // 100) if text.endswith("%") else int(text)


def pod_counts(replicas: int, weight: int, max_surge: int) -> tuple[int, int]:
    """(new pods, old pods) for a weight, the way Argo Rollouts v1.10 picks them without a traffic router.

    It compares the rounded-up and rounded-down number of new pods out of ``replicas`` and, when maxSurge
    allows an extra pod, out of ``replicas + 1``, and takes the split closest to the weight; the first one wins
    a tie. With a weight from 1 to 99 both versions keep at least one pod if there is room for two.
    """
    if replicas == 0:
        return 0, 0
    up, down = -(-replicas * weight // 100), replicas * weight // 100
    zero_allowed = weight in (0, 100) or (replicas == 1 and max_surge == 0)
    options = [(up, replicas)] if up < replicas or zero_allowed else []
    for total in (replicas, replicas + 1)[:2 if max_surge > 0 else 1]:
        if total > replicas:
            options.append((up, total))
        if (total * weight) % 100 != 50 and (down or zero_allowed):
            options.append((down, total))
    new, total = min(options, key=lambda o: abs(Fraction(o[0] * 100, o[1]) - weight))
    return new, total - new


def plan(rollout: dict) -> list[dict]:
    replicas = rollout["spec"].get("replicas", 1)
    max_surge = surge_pods(rollout["spec"]["strategy"]["canary"].get("maxSurge"), replicas)
    steps = rollout["spec"]["strategy"]["canary"].get("steps") or []
    weight, new, old, exact, out = 0, 0, replicas, True, []
    for i, step in enumerate(steps):
        if "setWeight" in step:
            weight = step["setWeight"]
            new, old = pod_counts(replicas, weight, max_surge)
            exact = new * 100 == (new + old) * weight
            out.append({"step": i, "action": f"setWeight {weight}", "new_pods": new, "old_pods": old,
                        "exact": exact, "moves_on": "when the new pods are available"})
        elif "pause" in step:
            pause = step["pause"] or {}
            moves_on = f"after {seconds(pause['duration'])}s" if "duration" in pause else "on promote (a person)"
            out.append({"step": i, "action": "pause", "new_pods": new, "old_pods": old, "exact": exact,
                        "moves_on": moves_on})
        else:
            out.append({"step": i, "action": next(iter(step)), "moves_on": "see the Argo Rollouts docs"})
    out.append({"step": len(steps), "action": "promote to stable", "new_pods": replicas, "old_pods": 0, "exact": True,
                "moves_on": "done"})
    return out


def peak_pods(doc: dict) -> int:
    """Most pods that run at once during an update, from the manifest alone."""
    replicas = doc["spec"].get("replicas", 1)
    if doc["kind"] == "Deployment":
        return replicas + surge_pods(doc["spec"]["strategy"]["rollingUpdate"].get("maxSurge"), replicas)
    strategy = doc["spec"]["strategy"]
    if "blueGreen" in strategy:
        return 2 * replicas                     # the full preview set runs beside the active one
    return replicas + surge_pods(strategy["canary"].get("maxSurge"), replicas)


def summary(doc: dict) -> dict:
    """How a strategy behaves during one update, read from its manifest."""
    replicas = doc["spec"].get("replicas", 1)
    if doc["kind"] == "Deployment":
        return {"kind": "Deployment (RollingUpdate)", "replicas": replicas, "peak_pods": peak_pods(doc),
                "both_versions_serve": True, "human_gate": False,
                "rollback": "kubectl rollout undo: another rolling update"}
    strategy = doc["spec"]["strategy"]
    if "blueGreen" in strategy:
        bg = strategy["blueGreen"]
        return {"kind": "Rollout (blueGreen)", "replicas": replicas, "peak_pods": peak_pods(doc),
                "both_versions_serve": False, "human_gate": not bg.get("autoPromotionEnabled", True),
                "rollback": f"point the active Service back while old pods live ({bg.get('scaleDownDelaySeconds', 30)}s)"}
    steps = strategy["canary"].get("steps") or []
    return {"kind": "Rollout (canary)", "replicas": replicas, "peak_pods": peak_pods(doc), "both_versions_serve": True,
            "human_gate": any("pause" in s and "duration" not in (s["pause"] or {}) for s in steps),
            "rollback": "abort: scale the stable ReplicaSet back to all replicas"}


def main(argv: list[str]) -> int:
    docs = [d for d in yaml.safe_load_all(Path(argv[1]).read_text(encoding="utf-8")) if d and d.get("kind") == "Rollout"]
    print(json.dumps(plan(docs[0]), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
