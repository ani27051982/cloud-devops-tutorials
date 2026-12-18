"""Lesson 06 unit tests: spread constraints, the PDB, and the arithmetic of a drain.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import yaml

import k8slesson as kl
from testkit import ROOT, one

LESSON = Path(__file__).resolve().parents[2]


def docs():
    return kl.docs(LESSON / "k8s")


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))


def test_cluster_has_the_two_zones_the_lesson_spreads_over():
    cluster = yaml.safe_load((ROOT / "tools" / "kind" / "cluster.yaml").read_text())
    zones = sorted(n["labels"]["topology.kubernetes.io/zone"] for n in cluster["nodes"]
                   if n["role"] == "worker" and "topology.kubernetes.io/zone" in n.get("labels", {}))
    assert zones == ["zone-a", "zone-b"]


def test_zone_spread_is_hard_and_host_spread_is_soft():
    dep = one(docs(), "Deployment", "orders")
    labels = dep["spec"]["template"]["metadata"]["labels"]
    rules = {c["topologyKey"]: c for c in kl.pod_spec(dep)["topologySpreadConstraints"]}
    zone, host = rules["topology.kubernetes.io/zone"], rules["kubernetes.io/hostname"]
    assert (zone["maxSkew"], zone["whenUnsatisfiable"]) == (1, "DoNotSchedule")
    assert host["whenUnsatisfiable"] == "ScheduleAnyway"
    for c in rules.values():
        assert c["labelSelector"]["matchLabels"].items() <= labels.items()
        assert c["matchLabelKeys"] == ["pod-template-hash"]


def test_pdb_selects_the_pods_and_allows_one_disruption():
    d = docs()
    dep, pdb = one(d, "Deployment", "orders"), one(d, "PodDisruptionBudget", "orders")
    assert pdb["spec"]["selector"]["matchLabels"] == dep["spec"]["selector"]["matchLabels"]
    assert pdb["spec"]["unhealthyPodEvictionPolicy"] == "AlwaysAllow"
    replicas, max_unavailable = dep["spec"]["replicas"], pdb["spec"]["maxUnavailable"]
    assert replicas - max_unavailable == 3  # disruptionsAllowed = healthy - (replicas - maxUnavailable)


def test_draining_one_zone_must_block_after_one_eviction():
    """4 pods, 2 per zone. Evict 1 in zone-a: its replacement may not go to zone-b (3 vs 1 is skew 2)
    and zone-a is cordoned, so it stays Pending; healthy = 3, so the PDB allows no second eviction."""
    dep, pdb = one(docs(), "Deployment", "orders"), one(docs(), "PodDisruptionBudget", "orders")
    per_zone = {"zone-a": dep["spec"]["replicas"] // 2, "zone-b": dep["spec"]["replicas"] // 2}
    per_zone["zone-a"] -= 1                          # first eviction
    skew_if_rescheduled_to_b = per_zone["zone-b"] + 1 - per_zone["zone-a"]
    assert skew_if_rescheduled_to_b > 1               # DoNotSchedule: Pending
    healthy = sum(per_zone.values())
    allowed = healthy - (dep["spec"]["replicas"] - pdb["spec"]["maxUnavailable"])
    assert allowed == 0                               # the second eviction gets HTTP 429
