# Container Apps: the orders service with probes that match its contract, Key Vault secrets and an HTTP scale rule

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure--cloud-azure-06-container-apps.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)

Author: Animesh Kumar Dubey

> Python 3.13, PyYAML 6.0.5, Docker, the orders image built from [apps/orders/go](../../../apps/orders/go/), pytest 9.2.0. No Azure subscription: the app YAML is checked statically and the same container runs locally with the YAML's env and probes. `make test` from inside this folder (35 unit and regression tests, 4 integration tests that run the container, about 15 seconds).

Builds on [01-managed-identity](../01-managed-identity/) (the user-assigned identity, AcrPull and Key Vault Secrets User) and the orders service in [apps/orders](../../../apps/orders/). Equivalents: [aws/06-ecs-fargate](../../aws/06-ecs-fargate/), [gcp/06-cloud-run](../../gcp/06-cloud-run/). Related in engineering-tutorials: [system-design/scalability/stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) and [system-design/scalability/auto-scaling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/auto-scaling).

![Clients reach the environment ingress over https only, which sends traffic on targetPort 8080 to replicas whose readiness probe passes. Each replica has a startup probe on /healthz/ready (2 s x 30), a liveness probe on /healthz/live (10 s x 3) and a readiness probe on /healthz/ready (5 s x 2). DATABASE_URL comes from a Key Vault reference through the managed identity, an HTTP scale rule targets 50 requests per replica between 2 and 10 replicas, and on SIGTERM the replica drains for 10 s plus 15 s inside a 35 s termination grace period](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  C[clients] -- https --> I["ingress, targetPort 8080"]
  I -- "only replicas whose readiness passes" --> R1["replica 1"]
  I --> R2["replica 2 .. 10"]
  KV[(Key Vault)] -- "secretRef database-url, via managed identity" --> R1
  K["HTTP scale rule: 50 concurrent requests per replica"] -. "adds / removes" .-> R2
  subgraph R1
    S["startup: /healthz/ready 2 s x 30"] --> L["liveness: /healthz/live 10 s x 3"]
    S --> RD["readiness: /healthz/ready 5 s x 2"]
  end
```

## The problem

The first draft (`app/first-draft.yaml`) deployed, answered requests in a quick test, and had 15 problems the checker now reports:

- **Liveness on `/healthz/ready`, no startup probe.** The orders service answers 503 on readiness while it warms up (and while its database is down). With liveness checking readiness every second, a slow start is killed after 3 seconds and restarts forever; a database outage restarts every replica at once.
- **`targetPort: 80`** while the app listens on `PORT` 8080: the revision never becomes healthy.
- **Secrets as values.** `DATABASE_URL` in plain env, a registry password stored as a Container Apps secret, no managed identity.
- **`:latest`** image, `allowInsecure: true`, traffic weights adding to 50, `cpu 0.5` with `2Gi` (not a Consumption size).
- **`minReplicas: 0`** and no scale rule: the first request after idle waits for a cold start, and the default HTTP rule scales at 10 concurrent requests.
- **Termination grace 30 s** for a service that drains for 10 s and then waits up to 25 s for in-flight requests.

## When to use it and when not to

**Use it when**

- You run HTTP services, workers or jobs in containers and want scale to zero or KEDA scale rules without operating Kubernetes.
- Revisions with traffic splitting, Dapr, managed identity and Key Vault references cover what you need.

**Do not use it when**

- You need Kubernetes APIs (operators, CRDs, DaemonSets, custom admission control): use AKS.
- The workload is a single function reacting to events with no container to maintain: [03-functions](../03-functions/).
- You need GPUs or very large instances beyond the workload profiles your region offers.

## Requirements

**Functional**

- The orders service behind https ingress, all traffic on the latest revision, one active revision at a time.
- `DATABASE_URL` from Key Vault through the app's user-assigned identity; the image pulled from ACR with the same identity (AcrPull), no registry password.

**Non-functional (`aca_lesson/checks.py`)**

- Startup probe tolerating at least 30 s of warm-up; liveness on `/healthz/live` only; readiness on `/healthz/ready`; every probe on the port the app listens on.
- `terminationGracePeriodSeconds` at least drain delay + shutdown grace + 5 s.
- At least 2 replicas, an explicit HTTP concurrency rule, max at or above min.
- Image pinned by tag or digest; Consumption sizes (memory = 2 x cpu, cpu 0.25 to 4 in steps of 0.25).

## How it works

**The YAML** (`app/containerapp.yaml`) is what `az containerapp create --yaml` takes. The parts that carry the service's contract:

```yaml
probes:
  - type: Startup     # 2 s x 30 = 60 s before the platform gives up on a cold start
    httpGet: {path: /healthz/ready, port: 8080}
  - type: Liveness    # only "is the process stuck": never depends on the database
    httpGet: {path: /healthz/live, port: 8080}
  - type: Readiness   # 503 while warming, while the database is down and while draining
    httpGet: {path: /healthz/ready, port: 8080}
scale:
  minReplicas: 2
  maxReplicas: 10
  rules:
    - name: http-concurrency
      http: {metadata: {concurrentRequests: "50"}}
```

**The checker** (`aca_lesson/checks.py`) reads the YAML the way a reviewer would: ports agree with `PORT`, probe budgets against the 30 s worst-case start, grace against `DRAIN_DELAY_SECONDS + SHUTDOWN_GRACE_SECONDS`, no secret values in config or env.

**The probe replay** (`aca_lesson/probes.py`) runs a probe the platform's way: poll every `periodSeconds`, succeed on the first 2xx/3xx, fail after `failureThreshold` failures in a row. `summary()` turns the YAML into its commitments (`make budgets`): startup 60 s, liveness restarts after 30 s, readiness removes a replica after 10 s, drain 25 s inside 35 s, and KEDA's HTTP scaler gives `ceil(concurrent / 50)` replicas clamped to 2..10 (120: 3; 260: 6; 800: 10). "Concurrent" is the platform's own measure: every 15 s it divides the number of requests of the last 15 s by 15. That is a request rate, not the number of requests in flight. An API that answers 300 requests a second in 80 ms has about 24 of them in flight, but Container Apps counts 300 and runs 6 replicas, so set the target from requests per second and replica.

## Run it

```bash
make check                          # the lesson YAML: no problems
make check FILE=app/first-draft.yaml
make budgets
make run                            # in one terminal: orders:dev with the YAML's env, 5 s warm-up
make probe                          # in another: the three probes against it
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_azure_containerapp_checks.py` | unit | the lesson YAML is clean; the first draft hits all 15 rules; Consumption sizes; startup budget; probe and target ports follow `PORT`; grace vs drain; digest pins; secret values, in config and in env; min/max |
| `tests/unit/test_azure_containerapp_probes.py` | unit | probes read from YAML with platform defaults; success, threshold and 3xx/404 rules; KEDA HTTP replica arithmetic |
| `tests/regression/test_azure_containerapp_report.py` | regression | the first draft's report; the budgets and replica counts |
| `tests/integration/test_azure_containerapp_local.py` | integration | the real container: the startup probe holds through a 6 s warm-up and then liveness and readiness pass; the first draft's liveness kills a 20 s warm-up after 3 failures; after SIGTERM readiness fails while liveness still passes; the container exits 0 inside the termination grace period |

**What only Azure shows.** That the YAML deploys (the schema is not validated offline), Key Vault reference resolution, the ingress and revision behaviour, and real KEDA scaling. The checks cover the contract; a deployment to a test environment covers the platform.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Restart loop on slow start | `test_first_draft_liveness_on_ready_restarts_a_slow_start` | startup probe with a budget over the worst start; liveness on `/healthz/live` |
| Every replica restarts in a database outage | liveness-on-ready rule | liveness never checks dependencies |
| Revision never healthy | targetPort and probe port rules | one `PORT`, used by ingress and probes |
| Requests cut off at deploy or scale-in | `test_stops_inside_termination_grace` | grace >= drain + shutdown grace + margin |
| Traffic sent to a draining replica | `test_sigterm_fails_readiness_but_not_liveness` | readiness fails on SIGTERM, drain delay before closing |
| Cold starts after idle | minReplicas rule | `minReplicas` >= 2 for user-facing services |
| Secret leaked in config or the portal | secret and env rules | Key Vault references with the managed identity |

## Real-world notes

- **Revisions.** Single revision mode replaces the old revision once the new one is ready; multiple revision mode with labels and traffic weights gives blue/green and canaries. Weights must add to 100.
- **Scale rules.** HTTP concurrency for APIs; a Service Bus or queue-length rule (KEDA scaler, with the managed identity) for workers like [04-service-bus](../04-service-bus/)'s consumer. Scale to zero suits workers and internal tools, rarely a user-facing API.
- **Workload profiles.** Consumption bills per second of vCPU and memory; dedicated profiles give larger sizes and fixed cost. Sizes outside the Consumption table are refused at deploy.
- **Probes' defaults.** Container Apps adds default probes when none are given (TCP on the target port); they say only that the port is open, which the orders service does before it is ready.
- **Infrastructure as code.** The same properties appear in Bicep (`Microsoft.App/containerApps`) and Terraform (`azurerm_container_app`); keep the checker pointed at whichever file the team deploys.
