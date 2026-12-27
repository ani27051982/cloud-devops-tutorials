# PodDisruptionBudgets and topology spread: 2 pods per zone, and a drain that cannot empty a zone

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0) with two workers labelled `topology.kubernetes.io/zone` `zone-a` and `zone-b` ([`tools/kind/cluster.yaml`](../../tools/kind/cluster.yaml)), kustomize v5.8.3, the shared `orders:dev` image. Run `make test` from inside this folder.

Builds on [03-probes-and-zero-downtime-rollouts](../03-probes-and-zero-downtime-rollouts/) (every evicted pod leaves through the same preStop and drain path) and [05-hpa-autoscaling](../05-hpa-autoscaling/) (which a PDB does **not** limit). Related in engineering-tutorials: [multi-region-active-active](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/multi-region-active-active) (the same failure-domain thinking one level up).

![kubectl drain on the zone-a worker calls the eviction API; the PDB allows the first eviction and refuses the second; the first pod's replacement is Pending because zone-a is cordoned and zone-b would exceed the skew](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
sequenceDiagram
  participant K as kubectl drain (zone-a worker)
  participant E as Eviction API + PDB (maxUnavailable 1)
  participant S as scheduler
  K->>K: cordon zone-a
  K->>E: evict pod 1 (zone-a)
  E-->>K: 201 (healthy 4, allowed 1)
  S->>S: replacement: zone-a cordoned, zone-b would be 3 vs 1 (skew 2): Pending
  K->>E: evict pod 2 (zone-a)
  E-->>K: 429 (healthy 3, allowed 0), retry every 5 s
  K->>K: timeout after 45 s, exit 1
  Note over K,S: kubectl uncordon: the replacement lands in zone-a, 2 and 2 again
```

## The problem

Without a spread rule only the scheduler's built-in preferences apply (`ScheduleAnyway`, a skew of 3 per node and 5 per zone): it tries to spread and promises nothing, so on a busy cluster 4 replicas can all land in zone-a, and losing that zone (or one node) takes the whole service down even though you paid for redundancy. Without a disruption budget, `kubectl drain` evicts every pod on a node as fast as it can; draining two nodes during a node-pool upgrade can evict all replicas within seconds, before any replacement is ready. Upgrades, autoscaler scale-downs and node maintenance are **voluntary** disruptions and happen every week in a managed cluster; they should never cost availability. The two features work together: topology spread decides where pods may go, and the PDB decides how many may be taken away at once. In this lesson the combination is strict enough that draining a whole zone stops after one pod, which is the point: the cluster refuses to make the spread worse than 1 vs 2 until capacity comes back.

## When to use it and when not to

**Use both when**

- the service has 2 or more replicas and is expected to survive a node or zone loss;
- the cluster runs over several zones (every managed cluster does) or you do node upgrades with drains;
- cluster-autoscaler or Karpenter removes nodes (both respect PDBs).

**Be careful when**

- replicas are 1: `maxUnavailable: 0` or `minAvailable: 1` blocks every drain forever; use `maxUnavailable: 1` and accept the short outage, or run 2 replicas;
- zones are unequal in capacity: `DoNotSchedule` leaves pods Pending; use `ScheduleAnyway` or `minDomains` and capacity planning;
- you expect a PDB to protect against rollouts, HPA scale-down, `kubectl delete pod` or a node crash: it does not.

## Requirements

**Functional**

- 4 replicas; zone constraint `maxSkew: 1`, `DoNotSchedule`; host constraint `maxSkew: 1`, `ScheduleAnyway`; both with `matchLabelKeys: [pod-template-hash]`;
- PDB `maxUnavailable: 1` on the same selector, `unhealthyPodEvictionPolicy: AlwaysAllow`.

**Non-functional (measured on kind)**

- after rollout the pods are exactly 2 in zone-a and 2 in zone-b; the PDB reports `disruptionsAllowed: 1`;
- `kubectl drain` of the zone-a worker (this lesson's pods only) fails within its 45 s timeout with "disruption budget" in its output, leaves 1 pod in zone-a, 2 in zone-b and 1 Pending, and `disruptionsAllowed: 0`;
- after `kubectl uncordon` the spread returns to 2 and 2 and `disruptionsAllowed` to 1.

## How it works

| File | What it is |
|---|---|
| [`k8s/deployment.yaml`](k8s/deployment.yaml) | 4 replicas with the two spread constraints |
| [`k8s/pdb.yaml`](k8s/pdb.yaml) | the PodDisruptionBudget |
| [`k8s/service.yaml`](k8s/service.yaml) | the Service |

The spread constraints:

```yaml
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: topology.kubernetes.io/zone
          whenUnsatisfiable: DoNotSchedule
          labelSelector: {matchLabels: {app.kubernetes.io/name: orders, app.kubernetes.io/instance: pdb-demo}}
          matchLabelKeys: [pod-template-hash]
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
```

Skew is "pods in this domain minus pods in the emptiest domain". With 4 pods and 2 zones the only placement with skew at most 1 is 2 and 2. Nodes without the topology key (the control plane here) are not candidates for a `DoNotSchedule` constraint. `matchLabelKeys: [pod-template-hash]` counts only pods of the same ReplicaSet, so during a rollout the new pods are spread among themselves instead of being skewed by the old ones. The hostname constraint is a preference: it spreads over nodes when it can but never leaves a pod Pending.

The budget:

```yaml
spec:
  maxUnavailable: 1
  unhealthyPodEvictionPolicy: AlwaysAllow
```

`disruptionsAllowed = currentHealthy - (expected - maxUnavailable)`: 4 - 3 = 1 at rest, 3 - 3 = 0 after one eviction until the replacement is ready. The eviction API (what `kubectl drain`, cluster-autoscaler and Karpenter call) answers `429 Too Many Requests` when it is 0, and the caller retries. `AlwaysAllow` lets pods that are running but not ready be evicted anyway, so a crash-looping pod cannot block node maintenance forever. Prefer `maxUnavailable` over `minAvailable`: it keeps working when the HPA changes the replica count.

Why the drain stops: after the first eviction zone-a has 1 pod and zone-b 2. The replacement may not go to zone-b (3 vs 1 is skew 2) and zone-a is cordoned, so it stays Pending (`FailedScheduling: didn't match pod topology spread constraints`). Healthy pods are 3, so the second eviction is refused until either the zone comes back or someone relaxes a rule. In a real three-zone cluster with spare capacity the replacement would start elsewhere in seconds and the drain would continue pod by pod.

## Run it

```bash
make deploy     # namespace orders-06
make zones      # which pod runs in which zone
make drain      # drain the zone-a worker (this lesson's pods only), 45 s timeout
make uncordon   # always run this after `make drain`
make test
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_spread_static.py`](tests/unit/test_spread_static.py) | kubeconform strict; the kind cluster has zone-a and zone-b; hard zone and soft host constraints on the right labels; PDB selector equals the Deployment's, `AlwaysAllow`; the drain arithmetic (skew 2, `disruptionsAllowed` 0 after one eviction) |
| regression | [`tests/regression/test_spread_render.py`](tests/regression/test_spread_render.py) | the render equals [`golden/k8s.yaml`](tests/regression/golden/k8s.yaml) |
| integration | [`tests/integration/test_drain_cluster.py`](tests/integration/test_drain_cluster.py) | on kind: 2 pods per zone; the drain fails on the budget, 1 Pending pod, 1 and 2 per zone, `disruptionsAllowed` 0; after uncordon 2 and 2 and 1 again (the node is uncordoned even when the test fails) |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| No PDB | node upgrades evict all replicas at once; brief outages during maintenance | a PDB per service with 2+ replicas |
| PDB with `minAvailable` = replicas, or 1 replica and `maxUnavailable: 0` | drains hang forever, node upgrades stall, autoscaler cannot remove nodes | `maxUnavailable: 1`; lint for "PDB allows 0 disruptions" |
| Crash-looping pod blocks a drain | `Cannot evict pod as it would violate the pod's disruption budget` while the pod is not even ready | `unhealthyPodEvictionPolicy: AlwaysAllow` |
| PDB selector matches nothing | `kubectl get pdb` shows `ALLOWED DISRUPTIONS 0` and `expectedPods 0`; protects nothing | same selector as the Deployment (the unit test compares them) |
| Hard zone spread, uneven capacity | pods Pending with `didn't match pod topology spread constraints` | spare capacity per zone, `ScheduleAnyway`, or `minDomains` |
| Spread skewed during rollouts | new pods all in one zone because old pods still count | `matchLabelKeys: [pod-template-hash]` |
| Expecting a PDB to stop deletes and rollouts | pods disappear despite the PDB | rollouts are governed by `maxUnavailable` in the Deployment, scale-down by HPA behavior |

## Real-world notes

- Managed node-pool upgrades (GKE surge upgrades, EKS managed node groups, AKS) drain nodes through the eviction API and respect PDBs, with a timeout after which some providers force the eviction anyway (GKE waits up to 1 hour per node). A blocking PDB shows up as an upgrade that takes days.
- Platform teams typically enforce "every Deployment with more than 1 replica has a PDB that allows at least 1 disruption" with an admission policy (Kyverno, Gatekeeper, ValidatingAdmissionPolicy).
- Three zones with `maxSkew: 1` and replicas a multiple of 3 is the common production layout; a zone outage then removes a third of capacity, which the HPA and cluster autoscaler replace in the remaining zones (with `ScheduleAnyway`, or a skew rule that allows it).
- Cross-zone traffic costs money on every major cloud; spreading pods is often paired with topology-aware routing (`trafficDistribution: PreferSameZone` on the Service; its older name `PreferClose` is deprecated) so requests stay in their zone when possible.
