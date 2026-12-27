# HPA autoscaling on CPU: metrics-server on kind, the HPA formula, and behavior that scales 1 to 3 to 5

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), metrics-server v0.9.1 (pinned release manifest, patched with `--kubelet-insecure-tls` for kind), `autoscaling/v2`, kustomize v5.8.3, `curlimages/curl:8.11.1` load, the shared `orders:dev` image. Run `make test` from inside this folder; the integration level takes 3 to 8 minutes.

Builds on [04-requests-limits-and-qos](../04-requests-limits-and-qos/) (utilization is a percentage of the CPU **request**) and [03-probes-and-zero-downtime-rollouts](../03-probes-and-zero-downtime-rollouts/) (new pods take traffic only when ready; removed pods drain). The theory, policies compared on four traffic shapes and the cost of each, is in engineering-tutorials: [auto-scaling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/auto-scaling); this lesson is the same control loop running for real.

![A load Deployment calls /burn through the Service; kubelet CPU numbers flow through metrics-server into the metrics API; the HPA computes desired replicas and its behavior policies limit the step](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  L[load: 4 curl loops<br/>/burn?ms=100] --> S[Service orders] --> D[Deployment orders<br/>request 100m, limit 500m]
  D -->|CPU| K[kubelet / cAdvisor] --> M[metrics-server v0.9.1] --> A[metrics.k8s.io]
  A -->|every 15 s| H[HPA: ceil n x util / 50<br/>min 1, max 5]
  H -->|+100% or +2 per 15 s<br/>-50% per 30 s after 60 s| D
```

## The problem

A fixed replica count is wrong twice a day: sized for the peak it wastes money for 20 hours, sized for the average it falls over at the peak. The Horizontal Pod Autoscaler changes `replicas` from a metric, and three details decide whether it helps. First, **CPU utilization is measured against the request**, not the limit and not the node: a pod with `cpu: 100m` using 500m is at 500%, and a pod without a CPU request cannot be scaled on utilization at all (`missing request for cpu`). Second, **the manifest must not set `replicas`**: the next `kubectl apply` or GitOps sync resets the count the HPA chose (lesson [01](../01-deployments-and-services/) shows apply resetting 3 to 2). Third, the **default behavior** scales down only after 300 s of lower recommendations and scales up by at most 4 pods or 100% per 15 s; that is safe, but often too slow up for spiky traffic and wastes 5 minutes of capacity after each spike. And none of it works without a metrics pipeline: on a fresh kind cluster `kubectl top` says `Metrics API not available` and the HPA shows `<unknown>/50%` forever.

## When to use it and when not to

**Use the HPA on CPU when**

- the service is stateless and CPU tracks load (request handling, rendering, JSON-heavy APIs);
- new pods are ready in seconds to a minute, faster than load changes;
- requests are set and roughly right ([04](../04-requests-limits-and-qos/)).

**Use something else, or more, when**

- the bottleneck is not CPU (IO-bound, waiting on a database, queue workers): scale on requests per second, in-flight requests or queue lag with custom or external metrics (Prometheus Adapter, KEDA);
- spikes are faster than pod start (a 10x flash crowd in 30 s): keep headroom, schedule a higher `minReplicas` before known events, shed load;
- the workload must scale to zero: KEDA or Knative;
- the pod is too small or too big rather than too few: VPA (do not let VPA and HPA act on the same CPU metric).

## Requirements

**Functional**

- metrics-server v0.9.1 from its release manifest, with one JSON patch for kind; `/apis/metrics.k8s.io/v1beta1/nodes` returns items;
- Deployment `orders` with `requests.cpu: 100m`, `limits.cpu: 500m` and **no** `replicas`;
- HPA `autoscaling/v2`: CPU `averageUtilization: 50`, `minReplicas: 1`, `maxReplicas: 5`;
- behavior: scale up with no stabilization, `+100%` or `+2` pods per 15 s (`selectPolicy: Max`); scale down after a 60 s window, at most `-50%` per 30 s.

**Non-functional (what the integration test measures)**

- the HPA reads a CPU value within 4 minutes of install (metrics-server's first scrapes);
- under the load generator, `orders` reaches at least 3 replicas within 7 minutes and never more than 5; the HPA records a `SuccessfulRescale` event.

## How it works

| File | What it is |
|---|---|
| [`addons/metrics-server/kustomization.yaml`](addons/metrics-server/kustomization.yaml) | the pinned release manifest as a remote resource, plus [`kind-insecure-tls.yaml`](addons/metrics-server/kind-insecure-tls.yaml) |
| [`k8s/deployment.yaml`](k8s/deployment.yaml), [`k8s/service.yaml`](k8s/service.yaml) | the scale target |
| [`k8s/hpa.yaml`](k8s/hpa.yaml) | the HPA |
| [`load/load.yaml`](load/load.yaml) | 4 curl loops on `/burn?ms=100`, as a Deployment you start and delete |

metrics-server on kind:

```yaml
resources:
  - https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.1/components.yaml
patches:
  - path: kind-insecure-tls.yaml      # adds --kubelet-insecure-tls
```

metrics-server scrapes every kubelet's `/metrics/resource` over HTTPS. kind's kubelets use self-signed serving certificates, so verification fails (`x509: cannot validate certificate`) and no metrics appear. The flag is for kind only; on real clusters kubelet serving certificates are signed by the cluster CA.

The HPA:

```yaml
  metrics:
    - type: Resource
      resource:
        name: cpu
        target: {type: Utilization, averageUtilization: 50}
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 0
      selectPolicy: Max
      policies:
        - {type: Percent, value: 100, periodSeconds: 15}
        - {type: Pods, value: 2, periodSeconds: 15}
    scaleDown:
      stabilizationWindowSeconds: 60
      policies:
        - {type: Percent, value: 50, periodSeconds: 30}
```

Every 15 s the controller computes `desired = ceil(current x currentUtilization / 50)`, does nothing if the ratio is within 10% of 1.0, applies the stabilization window (for scale-down: the highest recommendation of the last 60 s), limits the step by the policies and clamps to `[1, 5]`. The unit test implements the same arithmetic:

| Step | Pods | CPU per pod (of 100m request) | Recommendation | Allowed by policy | New count |
|---|---|---|---|---|---|
| 1 | 1 | 500% (capped by the 500m limit) | ceil(1 x 500/50) = 10 | max(+100% = 2, +2 = 3) = 3 | 3 |
| 2 | 3 | 500% | 30 | max(6, 5) = 6, then maxReplicas | 5 |
| after the load | 5 | ~0% | 1 | 60 s window, then -50% per 30 s | 5, 2, 1 (half of 5 is rounded down to 2) |
| tolerance | 4 | 54% | 4 x 1.08 = within 10% | | 4 |

The CPU limit is what makes the first reading 500% instead of "everything the node has": the 4 loops would happily use 4 cores. At 5 pods the 4 loops are still served by up to 4 busy pods at their 500m limit (measured on kind: 1.8 CPUs in total, about 360% per pod), far above the 50% target, so the HPA stays at `maxReplicas` and reports `ScalingLimited`.

## Run it

```bash
make metrics-server   # install and wait for `kubectl top nodes`
make deploy           # namespace orders-05
make load             # start the load generator
make watch            # kubectl get hpa -w (Ctrl-C)
make unload           # delete the load generator and watch it scale back down
make test
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_hpa_static.py`](tests/unit/test_hpa_static.py) | kubeconform strict; the HPA targets the Deployment, which has no `replicas` and has a CPU request; behavior values; the formula gives 1 to 3 to 5 under full load; tolerance and scale-down arithmetic; metrics-server pinned to a release and patched |
| regression | [`tests/regression/test_hpa_render.py`](tests/regression/test_hpa_render.py) | `k8s/` and `load/` renders equal [`golden/`](tests/regression/golden/) |
| integration | [`tests/integration/test_hpa_cluster.py`](tests/integration/test_hpa_cluster.py) | on kind: metrics-server serves node metrics, the HPA gets a reading at 1 replica, load scales orders to at least 3 ready replicas (at most 5), `SuccessfulRescale` event |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| No metrics pipeline | `kubectl get hpa` shows `<unknown>/50%`, condition `FailedGetResourceMetric` | install metrics-server; on kind add `--kubelet-insecure-tls` |
| No CPU request | `missing request for cpu in container orders` | set requests on every container (sidecars too) |
| `replicas` in the manifest | count resets on every sync, mid-peak | remove `replicas`; Argo CD users also `ignoreDifferences` on `/spec/replicas` |
| Request far below real use | utilization always high, HPA pinned at max | size requests from usage first ([04](../04-requests-limits-and-qos/)) |
| Flapping | replicas up and down every minute, rollout events everywhere | scale-down stabilization window, a smaller down policy |
| Too slow for spikes | errors for the first minute of every spike | aggressive scale-up policy, higher `minReplicas`, faster startup |
| New pods slow to become ready | during scale-up the HPA counts not-yet-ready pods as 0% CPU, so the next step waits for them | fast, honest readiness; startup probes for slow starters |
| `maxReplicas` reached | `ScalingLimited` condition true, latency grows | raise the max, add capacity, shed load; alert on `ScalingLimited` |

## Real-world notes

- CPU is the default because it is always available, not because it is the best signal. Teams with IO-bound services scale on requests per second per pod or in-flight requests from Prometheus (Prometheus Adapter or KEDA), with CPU as a second metric (the HPA takes the maximum over metrics).
- The HPA only adds pods; the cluster autoscaler (or Karpenter) adds nodes when pods are `Pending`. That second loop takes 1 to 3 minutes, so headroom or overprovisioning placeholder pods are common.
- Scale-down is where requests are lost: every removed pod goes through the shutdown path of [03](../03-probes-and-zero-downtime-rollouts/), and a PodDisruptionBudget ([06](../06-pdb-and-topology-spread/)) does **not** limit HPA scale-down (it only limits evictions).
- The default `scaleDown.stabilizationWindowSeconds` of 300 is conservative on purpose; 60 s here keeps the lesson short. Most production services keep 300 or more.
- Watch `kube_horizontalpodautoscaler_status_desired_replicas` versus `..._current_replicas` and the `ScalingLimited` condition; an HPA silently stuck at max is the most common surprise.
