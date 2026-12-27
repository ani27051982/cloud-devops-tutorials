# Probes and zero-downtime rollouts: measured 0 failed requests while every pod is replaced

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), kustomize v5.8.3, `curlimages/curl:8.11.1` as the in-cluster load generator, the shared `orders:dev` image. Run `make test` from inside this folder; the integration level takes about 4 minutes.

Builds on [01-deployments-and-services](../01-deployments-and-services/) and [02-configmaps-and-secrets](../02-configmaps-and-secrets/) (a config change is a rollout, so it must be lossless too). [06](../06-pdb-and-topology-spread/) applies the same shutdown path to node drains. Related in engineering-tutorials: [load-balancing](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/load-balancing) (active health checks, draining) and [graceful-degradation](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/graceful-degradation).

![A load pod sends requests through the Service; a new pod passes startup, readiness and liveness probes; an old pod leaves through preStop sleep 5 s, SIGTERM with a 5 s drain delay and up to 10 s of shutdown grace](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
sequenceDiagram
  participant L as load pod (3 curl loops)
  participant K as kube-proxy (every node)
  participant O as old pod
  participant N as new pod
  N->>N: startupProbe /healthz/live passes
  N->>N: readiness 503 for 5 s, then 200
  Note over K,N: new pod ready in the EndpointSlice, gets traffic
  N->>N: ready for minReadySeconds 2: counts as available
  Note over O: marked Terminating, removed from the EndpointSlice
  K-->>O: still routes new connections for up to ~1 s
  O->>O: preStop sleep 5 s (still serving)
  O->>O: SIGTERM: readiness 503, DRAIN_DELAY 5 s (still serving)
  O->>O: close listener, finish in-flight (up to 10 s), exit 0
  L->>K: about 50 req/s, all answered 200
```

## The problem

Deleting a pod starts two things at the same moment and nothing orders them: the kubelet sends SIGTERM to the container, and the control plane removes the pod from the Service's EndpointSlice, which every node's kube-proxy (and every ingress controller and cloud load balancer) applies some time later, typically a few hundred milliseconds to a second in kind and several seconds behind a cloud load balancer. A process that exits, or just closes its listener, on SIGTERM refuses every connection sent to it in that window. With 3 replicas, about 50 requests per second, and a rollout that removes 3 pods, the broken variant of this lesson loses requests on almost every run (the integration test requires at least one `000`). The start of a pod has the mirror problem: without a readiness probe a pod counts as ready when its container starts, before it has warmed up, and with `maxUnavailable: 1` the controller kills an old pod as soon as a new one "is ready". And a liveness probe pointed at the wrong endpoint (one that checks the database) turns a database blip into every pod restarting at once.

## When to use it and when not to

**Use all of it (three probes, surge-only rollout, preStop plus app drain) when**

- the service takes traffic through a Service, an Ingress or a cloud load balancer and clients see errors as failures (almost every HTTP or gRPC service);
- pods take noticeable time to become useful (JIT warm-up, caches, connection pools): startup and readiness probes;
- you run rollouts during business hours (you should be able to).

**Skip or simplify when**

- the workload takes no inbound traffic (queue consumers, Jobs): readiness has nothing to gate, and graceful shutdown means "stop pulling, finish the current message";
- the process starts in milliseconds and has no warm-up: the startup probe can go (keep readiness);
- a liveness probe cannot tell "wedged" from "busy": leave liveness out rather than restart healthy pods under load.

## Requirements

**Functional**

- startup probe `/healthz/live` every 1 s, up to 30 failures (30 s to start, 6x the 5 s startup delay);
- readiness `/healthz/ready` every 2 s, 2 failures (out of the Service within 4 s of a problem);
- liveness `/healthz/live` every 10 s, 3 failures; it never checks dependencies;
- rolling update `maxSurge: 1`, `maxUnavailable: 0`, `minReadySeconds: 2`, `progressDeadlineSeconds: 120`;
- shutdown: preStop `sleep` 5 s, then the app's `DRAIN_DELAY_SECONDS=5` (readiness 503, still serving), then up to `SHUTDOWN_GRACE_SECONDS=10` for in-flight requests: 20 s, inside `terminationGracePeriodSeconds: 30`.

**Non-functional (what the integration test measures)**

- 0 requests other than `200` out of more than 1,000 during `kubectl rollout restart` of 3 pods, measured inside the cluster through the Service;
- the broken overlay (no probes, no preStop, drain 0, `maxUnavailable: 1`) shows at least one failed request in up to 3 rollouts.

## How it works

| File | What it is |
|---|---|
| [`k8s/deployment.yaml`](k8s/deployment.yaml) | probes, strategy, preStop, env, grace period |
| [`k8s/service.yaml`](k8s/service.yaml) | the ClusterIP Service |
| [`broken/kustomization.yaml`](broken/kustomization.yaml), [`broken/remove-safety.yaml`](broken/remove-safety.yaml) | an overlay: a JSON patch that removes every safety net, so the diff is the lesson |

The three probes do different jobs:

```yaml
          startupProbe:          # until it passes, the other two do not run
            httpGet: {path: /healthz/live, port: http}
            periodSeconds: 1
            failureThreshold: 30
          readinessProbe:        # gets traffic from the Service only while 200
            httpGet: {path: /healthz/ready, port: http}
            periodSeconds: 2
            failureThreshold: 2
          livenessProbe:         # restart the container after 3 x 10 s of no answer
            httpGet: {path: /healthz/live, port: http}
            periodSeconds: 10
            failureThreshold: 3
```

| Probe | Question | On failure | Endpoint here |
|---|---|---|---|
| startup | has the process started? | restart after 30 s | `/healthz/live` |
| readiness | should it get traffic now? | removed from endpoints, not restarted | `/healthz/ready`: 503 while starting, draining or when the database is down |
| liveness | is it wedged beyond repair? | container restarted | `/healthz/live`: 200 as long as the HTTP server answers |

The shutdown sequence:

```yaml
      terminationGracePeriodSeconds: 30
          env:
            - {name: DRAIN_DELAY_SECONDS, value: "5"}
            - {name: SHUTDOWN_GRACE_SECONDS, value: "10"}
          lifecycle:
            preStop:
              sleep:
                seconds: 5
```

| t (s) | What happens | Serving? |
|---|---|---|
| 0 | pod Terminating, removed from the EndpointSlice; preStop sleep starts | yes, for connections kube-proxy still sends |
| 5 | SIGTERM; the app's readiness says `DRAINING` (for load balancers that health-check the pod) | yes, for `DRAIN_DELAY` 5 s |
| 10 | listener closed; in-flight requests get up to 10 s | in-flight only |
| at most 20 | `shutdown complete`, exit 0 | no |
| 30 | SIGKILL if still running (never reached) | |

The `sleep` action is built into the kubelet (GA in Kubernetes 1.34); the image is distroless, so the old `exec: [sh, -c, "sleep 5"]` trick is not available. The preStop sleep covers kube-proxy and in-cluster clients; the app's own drain delay covers anything that decides by health-checking the pod. The unit test asserts `5 + 5 + 10 < 30`.

`maxUnavailable: 0` plus `maxSurge: 1` means capacity never drops: a fourth pod starts, becomes ready, stays ready for `minReadySeconds: 2`, and only then one old pod starts leaving. `progressDeadlineSeconds: 120` turns a stuck rollout (new pods never ready) into `ProgressDeadlineExceeded` that `kubectl rollout status` and CD tools report as a failure, while the old pods keep serving.

The test: a load pod (`kl.curl_loop`) runs 3 parallel loops of `curl -s -o /dev/null -m 2 -w '%{http_code}\n' http://orders/version` with 50 ms pauses for 90 s; after 8 s of steady state the test runs `kubectl rollout restart` and waits for the rollout; then it reads the pod's log and counts status codes.

## Run it

```bash
make deploy          # namespace orders-03
make load-rollout    # load pod + rollout restart, then the status code counts
make deploy-broken   # the broken overlay in namespace orders-03-broken
make test
make clean clean-broken
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_probes_static.py`](tests/unit/test_probes_static.py) | kubeconform strict for both variants; probe endpoints (liveness never on readiness); startup budget at least 5x the startup delay; readiness reacts within 4 s; surge-only strategy with a deadline; shutdown budget 5 + 5 + 10 = 20 < 30; the broken overlay removes exactly the probes, preStop and drain |
| regression | [`tests/regression/test_probes_render.py`](tests/regression/test_probes_render.py) | both renders equal [`golden/`](tests/regression/golden/) |
| integration | [`tests/integration/test_rollout_cluster.py`](tests/integration/test_rollout_cluster.py) | on kind: more than 1,000 requests and 0 failures while 3 pods are replaced; the broken variant fails some requests |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| App exits on SIGTERM, no preStop | `connection refused` / `502` spikes at every deploy and node drain | preStop sleep (5 s in-cluster, 10 to 15 s behind cloud load balancers) plus app drain |
| No readiness probe | errors right after each new pod starts; rollouts "succeed" with cold pods | readiness that reflects warm-up |
| Liveness checks the database | DB failover restarts every pod at once, which makes recovery slower | liveness on the process only, dependencies in readiness |
| Liveness too aggressive under load | `Liveness probe failed: timeout` then restart loops at peak traffic | timeouts of seconds, 3 or more failures, or no liveness probe |
| preStop + drain + shutdown > grace period | `SIGKILL`, in-flight requests cut, exit code 137 | budget like the table above; the unit test enforces it |
| Rollout never becomes ready | `kubectl rollout status` waits; old pods keep serving | `progressDeadlineSeconds`, alert on `ProgressDeadlineExceeded`, roll back |
| Long-lived connections (HTTP keep-alive, gRPC) | clients keep using the old pod until it closes them | send `Connection: close` / GOAWAY while draining; client retries on idempotent calls |

## Real-world notes

- Behind cloud load balancers that target pods directly (AWS ALB IP mode, GKE NEGs) deregistration takes 10 to 30 s; teams raise the preStop sleep accordingly and set the target group's deregistration delay to match. The grace period then grows to 60 s or more.
- Pod readiness gates (`readinessGates`) let the AWS Load Balancer Controller hold a pod out of "ready" until the load balancer itself reports it healthy, closing the start-up side of the same race.
- Service meshes add their own sidecar shutdown ordering (Envoy must outlive the app); native sidecars (Kubernetes 1.33+) are terminated after the main containers, which fixes most of that.
- The cheapest, most valuable test a platform team can run is the one in this lesson: a load loop during a rollout, in CI, for every service template.
- Client-side retries for idempotent requests (with backoff and a budget) are the second line of defence; they hide the rare loss this lesson removes, but never replace graceful shutdown.
