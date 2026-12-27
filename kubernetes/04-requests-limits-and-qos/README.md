# Requests, limits and QoS classes: CPU throttling measured, an OOMKill on purpose

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), kustomize v5.8.3, `polinux/stress:1.0.4` for the memory hog, `curlimages/curl:8.11.1` for load, the shared `orders:dev` image and its `/burn?ms=` endpoint. Run `make test` from inside this folder.

Builds on [01-deployments-and-services](../01-deployments-and-services/). [05-hpa-autoscaling](../05-hpa-autoscaling/) needs the CPU request set here (utilization is measured against it). Related in engineering-tutorials: [vertical-vs-horizontal](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/vertical-vs-horizontal) and [latency-percentiles-capacity-planning](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/latency-percentiles-capacity-planning).

![Load hits a Guaranteed pod whose 250m CPU limit becomes a CFS quota of 25 ms per 100 ms; a Burstable pod has only cpu.weight; a memory hog over its 64Mi limit is OOM-killed; the test reads cAdvisor and pod status](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  L[curl x4<br/>/burn?ms=200] --> G[Guaranteed<br/>cpu 250m = limit]
  L --> B[Burstable<br/>request 100m, no CPU limit]
  G --> Q[cpu.max 25000 100000<br/>throttled]
  B --> W[cpu.weight only<br/>never throttled]
  H[memory-hog<br/>128 MB in 64Mi] --> O[memory.max 64Mi<br/>OOMKilled]
  Q --> M[cAdvisor<br/>throttled / periods]
  O --> S[pod status<br/>reason OOMKilled]
```

## The problem

Requests and limits look like two numbers and do four different things. The **request** is what the scheduler reserves on a node and what CPU shares are weighted by; the **limit** is what the kernel enforces. A pod without requests is scheduled onto a node as if it needed nothing, so ten of them can land on a node that has room for two, and when memory runs short they are the first evicted. A CPU limit is a CFS quota: with `cpu: 250m` the container gets 25 ms of CPU per 100 ms period and is then **paused** until the next period, even if the node has 3 idle cores. A request that needs 200 ms of CPU therefore takes at least 725 ms of wall time (eight slices of 25 ms with seven pauses of 75 ms between them), and a 4-thread burst is throttled in almost every period (the integration test requires a throttled ratio above 20% and typically sees far more). A memory limit is not a slowdown: when the container needs more and the kernel can reclaim nothing, it kills the process (`OOMKilled`, exit 137), the pod restarts, and in a Deployment that becomes `CrashLoopBackOff`.

## When to use it and when not to

| Class | When | Trade-off |
|---|---|---|
| Guaranteed (requests = limits, CPU and memory) | latency-critical services, databases, anything that must not be evicted; needed for exclusive CPUs (static CPU manager) | no bursting: idle CPU on the node is not used, throttling if the limit is tight |
| Burstable (requests set, limits higher or no CPU limit) | most stateless services: memory limit = request or a bit above, **no CPU limit** | under contention it only gets its request's share; noisy neighbours possible |
| BestEffort (nothing) | almost never in production; scratch jobs on dedicated nodes | first to be evicted, can starve |

Do not set a CPU limit just because a linter asks for one: for most services the request (for scheduling and fair share) plus a memory limit is the better default. Set a CPU limit when you need predictable performance for benchmarking, multi-tenant fairness you cannot get from requests, or Guaranteed QoS.

## Requirements

**Functional**

- three Deployments of `orders:dev` with QoS `Guaranteed` (250m/64Mi = limits), `Burstable` (requests 100m/32Mi, memory limit 64Mi, no CPU limit) and `BestEffort` (no resources), each with a Service;
- a `memory-hog` Pod (`stress --vm 1 --vm-bytes 128M`) with a 64Mi limit and `restartPolicy: Never`.

**Non-functional (measured on kind)**

- the API reports `qosClass` Guaranteed, Burstable, BestEffort for the three pods (and Guaranteed for the hog);
- 40 s of 4 parallel `/burn?ms=200` loops: the Guaranteed pod's `container_cpu_cfs_throttled_periods_total / container_cpu_cfs_periods_total` is above 0.2, the Burstable pod's throttled count is 0;
- the hog ends with `terminated.reason: OOMKilled`.

## How it works

| File | What it is |
|---|---|
| [`k8s/guaranteed.yaml`](k8s/guaranteed.yaml), [`k8s/burstable.yaml`](k8s/burstable.yaml), [`k8s/besteffort.yaml`](k8s/besteffort.yaml) | Deployment + Service each; only the `resources` block differs |
| [`oom/memory-hog.yaml`](oom/memory-hog.yaml) | the stress pod |

The three resource blocks:

```yaml
# Guaranteed                    # Burstable                     # BestEffort
resources:                      resources:                      # (none)
  requests: {cpu: 250m,           requests: {cpu: 100m,
             memory: 64Mi}                   memory: 32Mi}
  limits:   {cpu: 250m,           limits:   {memory: 64Mi}
             memory: 64Mi}
```

The kubelet's rule (implemented in the unit test as `qos_class`): **Guaranteed** if every container has CPU and memory limits and requests equal to them (a request defaults to its limit), **BestEffort** if no container has any request or limit, **Burstable** otherwise. Init and sidecar containers count.

What the kernel gets (cgroup v2):

| Field | Guaranteed | Burstable | Meaning |
|---|---|---|---|
| `cpu.max` | `25000 100000` | `max 100000` | quota per period: 25 ms of each 100 ms |
| `cpu.weight` | from 250m | from 100m | share when CPUs are contended |
| `memory.max` | 64Mi | 64Mi | hard limit: OOM kill above it |
| `oom_score_adj` | -997 | between | which process the node's OOM killer picks first |

`/burn?ms=200` spins one goroutine for 200 ms of wall time. With 4 concurrent requests the Guaranteed pod wants 4 CPUs and gets 0.25: it is throttled in almost every 100 ms period it runs. The Burstable pod has no quota (`max`), so it never shows a throttled period; it simply uses idle cores. The test reads both counters from the kubelet's cAdvisor endpoint through the API server:

```bash
kubectl get --raw /api/v1/nodes/<node>/proxy/metrics/cadvisor | grep container_cpu_cfs_
```

The memory hog:

```yaml
      command: ["stress"]
      args: ["--vm", "1", "--vm-bytes", "128M", "--vm-hang", "1"]
      resources:
        limits: {cpu: 100m, memory: 64Mi}
```

`stress` forks a worker that touches 128 MB; at 64 MiB the cgroup's OOM killer fires. On cgroup v2 the kubelet sets `memory.oom.group`, so the whole container is killed (exit 137); the container runtime records the OOM event and the kubelet reports `reason: OOMKilled`. QoS class does not protect you here: the hog is Guaranteed. QoS matters when the **node** runs out of memory, not at a container's own limit. Even there the kubelet does not sort by class: it evicts pods that use more than their requests first (a BestEffort pod always does), lower priority first, and Guaranteed pods last.

## Run it

```bash
make deploy        # namespace orders-04
make qos           # qosClass of every pod
make burn          # 30 s of /burn on the guaranteed pod, then the CFS counters
make oom           # the memory hog; shows the termination reason
make test
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_qos_static.py`](tests/unit/test_qos_static.py) | kubeconform strict; the QoS class computed from each manifest; 250m = 25 ms per 100 ms; Burstable has no CPU limit; the hog asks for 2x its limit and is Guaranteed; Services select their Deployments |
| regression | [`tests/regression/test_qos_render.py`](tests/regression/test_qos_render.py) | `k8s/` and `oom/` renders equal [`golden/`](tests/regression/golden/) |
| integration | [`tests/integration/test_qos_cluster.py`](tests/integration/test_qos_cluster.py) | on kind: the API's `qosClass` for each pod; throttled ratio above 0.2 for the 250m limit and 0 for no limit under the same load; the hog is `OOMKilled` |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| CPU limit too tight | p99 latency several times p50, `container_cpu_cfs_throttled_periods_total` rising, CPU usage looks low | raise or remove the CPU limit; keep the request |
| Memory limit below the working set | `OOMKilled`, exit 137, `CrashLoopBackOff` | size from real usage (VPA recommendations, `container_memory_working_set_bytes` p99 plus headroom) |
| Runtime ignores the cgroup | JVM or Node heap sized from the node's memory, then OOM | container-aware runtimes (`-XX:MaxRAMPercentage`, `GOMEMLIMIT`, `--max-old-space-size`) |
| No requests (BestEffort) | overcommitted nodes, evictions under memory pressure, noisy neighbours | requests on every container; a LimitRange with defaults per namespace |
| Requests far above usage | nodes "full" at 20% real CPU; cluster bill doubles | right-size from metrics; VPA in recommendation mode |
| Sum of limits far above node capacity | node-level OOM kills and evictions under load | ResourceQuota on limits; keep memory limit close to request |

## Real-world notes

- Many platform teams run **no CPU limits** on latency-sensitive services and rely on requests for fairness; Guaranteed is reserved for databases and workloads that need pinned CPUs.
- Memory is the opposite: limit equals request (or close) is the common rule, so a pod is never scheduled on memory it may not get.
- Throttling hides in averages: a pod at "40% of its limit" averaged over a minute can be throttled in most 100 ms periods during bursts. Alert on the throttled ratio, not on utilization.
- Namespaces get a `LimitRange` (default requests and limits for containers that set none) and a `ResourceQuota` (total requests and limits) so one team cannot fill the cluster; with a quota on `requests.cpu`, every pod must set requests or be rejected.
- In-place pod resize (`resize` subresource, GA since 1.35) changes requests and limits without restarting the container; VPA can use it instead of evicting pods.
