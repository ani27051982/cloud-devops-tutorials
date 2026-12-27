# Cloud Run: the orders service with the PORT contract, a startup probe, Secret Manager and a drain that fits in 10 seconds

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp--cloud-gcp-06-cloud-run.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

Author: Animesh Kumar Dubey

> Python 3.13, PyYAML 6.0.5, Docker, the orders image built from [apps/orders/go](../../../apps/orders/go/), pytest 9.2.0. No Google Cloud project: the service YAML is checked statically and the same container runs locally the way Cloud Run runs it (PORT injected from `containerPort`, traffic after the startup probe, SIGKILL 10 s after SIGTERM). `make test` from inside this folder (26 unit and regression tests, 5 integration tests that run the container, about 20 seconds).

Builds on [01-iam-and-service-accounts](../01-iam-and-service-accounts/) (the `orders-api` service account and its Secret Manager grant) and the orders service in [apps/orders](../../../apps/orders/). Equivalents: [aws/06-ecs-fargate](../../aws/06-ecs-fargate/), [azure/06-container-apps](../../azure/06-container-apps/). Related in engineering-tutorials: [system-design/scalability/stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services), [system-design/scalability/auto-scaling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/auto-scaling) and [system-design/architectures/serverless](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/serverless).

![An external HTTPS load balancer is the only way in (ingress internal-and-cloud-load-balancing) and sends all traffic to the latest revision. The Cloud Run front end routes to instances whose startup probe on /healthz/ready (2 s x 30) has passed, up to 80 requests each. Each instance gets PORT=9090 from containerPort and DATABASE_URL from Secret Manager through the orders-api service account; a liveness probe on /healthz/live (10 s x 3) restarts a hung instance. The autoscaler keeps 1 to 20 instances of 1 vCPU and 512 MiB, and on SIGTERM an instance has 10 s before SIGKILL, inside which the 8 s shutdown grace fits](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  C[clients] -- https --> LB["external HTTPS load balancer"]
  LB -- "ingress: internal-and-cloud-load-balancing" --> F["Cloud Run front end"]
  F -- "only instances whose startup probe passed, 80 requests each" --> I1["instance 1 (min 1)"]
  F --> I2["instances 2 .. 20"]
  SM[(Secret Manager)] -- "orders-database-url, read as orders-api" --> I1
  subgraph I1
    P["PORT=9090 from containerPort"] --> S["startup: /healthz/ready 2 s x 30"]
    S --> L["liveness: /healthz/live 10 s x 3"]
  end
  T["SIGTERM"] -. "10 s, then SIGKILL" .-> I2
```

## The problem

The first draft (`service/first-draft.yaml`) is what `gcloud run deploy` with defaults plus a few hand edits looks like. The checker reports 14 problems:

- **`PORT` set by hand.** Cloud Run reserves `PORT` and fills it from `containerPort`; a service that sets it is refused. The opposite mistake, an image that ignores `$PORT` and listens on its own default, never passes its startup probe.
- **No startup probe, liveness on `/healthz/ready`.** Without a startup probe Cloud Run routes traffic once the port opens (a TCP check), before the orders service has its database pool; with liveness on readiness, a database outage restarts every instance.
- **A drain that cannot finish.** `DRAIN_DELAY_SECONDS=10` plus `SHUTDOWN_GRACE_SECONDS=15` is a 25 s shutdown; Cloud Run sends SIGKILL 10 s after SIGTERM and has no setting to extend it. In-flight requests are cut off at every deploy and scale-in.
- **0.5 CPU with concurrency 80 and 8 GiB.** Below 1 vCPU Cloud Run allows one request per instance; 8 GiB needs at least 2 vCPUs. The deploy is refused, and if the CPU were raised by hand the cost would be four times the need.
- **Defaults that cost later.** Ingress `all` (the load balancer and Cloud Armor can be skipped by calling the `run.app` URL), the default compute service account (Editor on the project), `:latest`, `DATABASE_URL` as a plain value, a 300 s request timeout for callers that give up after 60 s, `minScale 0` (a cold start after every idle period), no `maxScale` (a spike opens more database connections than Postgres allows), and traffic adding up to 90.

## When to use it and when not to

**Use it when**

- The workload is a stateless HTTP or gRPC container (or a job that runs to completion) and you want per-request scaling, scale to zero and revisions with traffic splitting, without a cluster.
- Requests finish in minutes, and the 10 s shutdown window is enough to finish in-flight work.

**Do not use it when**

- You need Kubernetes APIs, sidecars beyond what Cloud Run supports, node-level access or DaemonSets: use GKE.
- The unit of work is a single event handler with no container to maintain: [03-cloud-functions](../03-cloud-functions/) (which runs on Cloud Run underneath).
- Work must continue after the response is sent and the CPU is throttled: set CPU always allocated, or use a Cloud Run job or a worker pool.

## Requirements

**Functional**

- The orders service reachable only through the external load balancer, all traffic on the latest revision.
- `DATABASE_URL` from Secret Manager, read as the `orders-api` service account; the image pinned in Artifact Registry.

**Non-functional (`run_lesson/checks.py`)**

- Listen on `$PORT`; never set `PORT`; probes on `containerPort`.
- Startup probe tolerating at least 30 s of warm-up; liveness on `/healthz/live` only.
- `DRAIN_DELAY_SECONDS + SHUTDOWN_GRACE_SECONDS` at most 9 s (10 s window, 1 s margin).
- At least 1 vCPU for concurrency above 1; vCPUs matching the memory size (more than 512 MiB: 0.5, more than 1 GiB: 1, more than 4 GiB: 2, more than 8 GiB: 4, more than 16 GiB: 6, more than 24 GiB: 8).
- Request timeout no longer than callers wait (60 s); `minScale` at least 1; an explicit `maxScale`.

## How it works

**The YAML** (`service/orders.yaml`) is a Knative `Service`, what `gcloud run services replace` takes. The parts that carry the contract:

```yaml
autoscaling.knative.dev/minScale: "1"   # one warm instance, no cold start after idle
autoscaling.knative.dev/maxScale: "20"  # 20 x pool of 10 = 200 database connections
containerConcurrency: 80                # requests per instance before the autoscaler adds one
ports:
  - containerPort: 9090                 # Cloud Run sets PORT=9090; the app reads it
env:
  - {name: DRAIN_DELAY_SECONDS, value: "0"}    # the front end stops routing on SIGTERM; no need to wait
  - {name: SHUTDOWN_GRACE_SECONDS, value: "8"} # in-flight requests get 8 s of the 10 s window
startupProbe:                           # 2 s x 30 = 60 s; traffic only after the first 2xx
  httpGet: {path: /healthz/ready, port: 9090}
livenessProbe:                          # "is the process stuck", never the database
  httpGet: {path: /healthz/live, port: 9090}
```

The file sets no readiness probe, which Cloud Run offers for instances that can become unready later. For shutdown none is needed: Cloud Run stops routing to an instance when it sends SIGTERM, so the drain delay that a Kubernetes-style platform needs (see [azure/06-container-apps](../../azure/06-container-apps/)) is wasted time here and is set to 0.

**The checker** (`run_lesson/checks.py`) reads the YAML against the platform's rules (CR001 to CR015). `capacity()` turns the scale settings into commitments (`make capacity`): 1 to 20 instances, 1,600 requests in flight at most, 200 database connections at max scale with the orders service's pool of 10, 1 vCPU always on. The limit holds per revision: right after a deploy the old and the new revision together can hold up to twice as many, and in a spike Cloud Run may pass the limit for a short time, so leave room below the database's own limit.

**The local run** (`tests/integration/`) starts the orders image with the YAML's env and `PORT=9090`, as Cloud Run would, then replays the probes with `run_lesson/probes.py` (poll every `periodSeconds`, pass on the first 200 to 399, fail after `failureThreshold` in a row) and stops the container with `docker stop -t 10`, which is Cloud Run's SIGTERM-then-SIGKILL.

## Run it

```bash
make check                              # the lesson YAML: no problems
make check FILE=service/first-draft.yaml
make capacity
make run                                # in one terminal: orders:dev on PORT 9090, 5 s warm-up
make probe                              # in another: startup then liveness against it
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_gcp_run_service.py` | unit | the lesson YAML is clean; the first draft hits 14 rules; probe ports follow `containerPort`; the startup budget; shutdown inside 10 s; the CPU, memory and concurrency table; memory units; capacity arithmetic; probe replay success and threshold rules |
| `tests/regression/test_gcp_run_report.py` | regression | the first draft's report and the capacity numbers |
| `tests/integration/test_gcp_run_container.py` | integration | the real container on the injected `PORT` 9090: the startup probe sees 503 through a 5 s warm-up and then passes, and liveness passes; without `PORT` the image listens on 8080 and the startup probe never passes; with the lesson's env `docker stop -t 10` ends in exit 0 inside 10 s; with the draft's env and one request in flight it ends in SIGKILL (exit 137); one instance answers 80 concurrent order requests |

**What only Google Cloud shows.** That the YAML deploys (the API validates more than the checker does), the Secret Manager and service account wiring, the load balancer and serverless NEG, real cold starts with startup CPU boost, and the autoscaler's behaviour under load. The checks cover the contract; a deploy to a test project covers the platform.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Revision never becomes ready | `test_image_that_ignores_port_never_starts`, CR004/CR005 | read `$PORT`; let Cloud Run set it from `containerPort` |
| Requests reach an instance that is not ready | CR006 | a startup probe on `/healthz/ready` with a budget over the worst start |
| Every instance restarts in a database outage | CR007 | liveness on `/healthz/live` only |
| Requests cut off at deploy or scale-in | `test_first_draft_drain_is_killed`, CR008 | shutdown at most 9 s; no drain delay on Cloud Run |
| Deploy refused for CPU and memory | CR010, CR011 | 1 vCPU or more for concurrency above 1; vCPUs matching memory |
| Database runs out of connections in a spike | CR014, `capacity()` | `maxScale` x pool size below the database's limit |
| Cold start on the first request after idle | CR013 | `minScale` 1 or more for user-facing services |
| Load balancer and Cloud Armor bypassed | CR001 | ingress `internal-and-cloud-load-balancing` |

## Real-world notes

- **CPU allocation.** By default CPU is allocated only while a request is being handled; background work after the response (an outbox publisher, a metrics flush) is throttled. `run.googleapis.com/cpu-throttling: "false"` keeps it allocated and is billed for the instance's whole lifetime.
- **Concurrency.** 80 is the default and suits I/O-bound services; CPU-heavy handlers want fewer, so one slow request does not slow 79 others. Load-test with the real handler before raising it.
- **Revisions and rollouts.** `gcloud run deploy --no-traffic` plus tagged revisions and traffic percentages gives canaries; the percentages must add up to 100.
- **Direct VPC egress or a connector** is needed to reach a private Cloud SQL or Memorystore address; Cloud SQL can also use the built-in Cloud SQL connection.
- **Infrastructure as code.** The same fields appear in Terraform (`google_cloud_run_v2_service`) with v2 names (`max_instance_request_concurrency`, `scaling.min_instance_count`); keep the checker pointed at whichever file the team deploys.
