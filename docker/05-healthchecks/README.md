# Healthchecks: a 5.9 MB probe in a shell-less image, `starting` to `healthy`, and what `unhealthy` does not do

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--docker-05-healthchecks.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)

Author: Animesh Kumar Dubey

> Docker Engine 29, `golang:1.27`, `gcr.io/distroless/static-debian12:nonroot`, `postgres:17.12` for the outage test, kubeconform v0.7.0. From this folder: `make test`; `make image watch` prints the health status while the service starts.

Builds on [04-signals-and-graceful-shutdown](../04-signals-and-graceful-shutdown/) (readiness turns 503 while draining). Next: [06-compose-local-stack](../06-compose-local-stack/), which waits on these health states. Section index: [docker/](../). Related: [load balancing](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/load-balancing) (active health checks take a backend out of rotation the same way) and [graceful degradation](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/graceful-degradation). On Kubernetes: [kubernetes/03-probes-and-zero-downtime-rollouts](../../kubernetes/03-probes-and-zero-downtime-rollouts/).

![The HEALTHCHECK in the image runs a static Go probe that calls /healthz/ready on the orders service; the exit code becomes the container's health status, which docker inspect reports and compose depends_on waits for; Kubernetes ignores it and uses its own probes](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
stateDiagram-v2
  [*] --> starting
  starting --> starting: failure inside start-period (not counted)
  starting --> healthy: first success
  healthy --> unhealthy: 3 failures in a row (retries=3)
  unhealthy --> healthy: one success
  note right of unhealthy: Docker does not restart the container
```

## The problem

Without a healthcheck, Docker knows only whether the process exists. A service that started but cannot reach its database, or is deadlocked, shows as `Up 3 hours` and keeps receiving traffic from anything that trusts that. Compose starts dependants as soon as the container exists, so the app's first queries hit a PostgreSQL that is still initialising.

Adding `HEALTHCHECK CMD curl -f http://localhost:8080/` is the usual answer and fails twice in a minimal image: there is no `curl` (and no shell to run a `CMD` string) in distroless, and installing curl adds its libraries and their CVEs back. This lesson builds a **5.9 MB static probe** (one GET, exit 0 on 200) from [probe/main.go](probe/main.go) and copies it next to the service.

The timing matters as much as the command. With `--interval=5s --retries=3` an outage is reported after **at most about 15 s** when each probe fails at once, and after about **21 s** when each one hangs until the probe's 2 s timeout, because Docker counts the interval from the end of the previous probe; the 30 s `--start-period` keeps a slow start from being reported as a failure, and `--start-interval=1s` reports `healthy` within a second of the service being ready instead of up to 5 s later.

## When to use it and when not to

**Use a HEALTHCHECK** for anything run by Docker or Compose (local stacks, single hosts, CI service containers): `depends_on: condition: service_healthy` and `docker ps` both read it.

**Probe readiness, not just liveness**, when the status should mean "can serve": here `/healthz/ready` is 503 while starting (`STARTING`), draining (`DRAINING`) or when the database is down (`DB_DOWN`).

**Do not** expect it to heal anything: plain Docker only reports `unhealthy` (Swarm replaces the task; Compose and `docker run` do not restart it). **Do not** rely on it in Kubernetes: the kubelet ignores `HEALTHCHECK` and runs the probes in the pod spec, written here in [kubernetes-probes.yaml](kubernetes-probes.yaml).

## Requirements

**Functional**

- The runtime image has a `HEALTHCHECK` in exec form that runs `/probe /healthz/ready`; the probe is built in its own stage from its own build context.
- A start-up delay of 5 s gives `starting` (with failed probes logged as `STARTING`), then `healthy`, never `unhealthy`.
- With PostgreSQL stopped, the container becomes `unhealthy` with `DB_DOWN` in the health log and is **still running with RestartCount 0**; when PostgreSQL is back it becomes `healthy` again.
- `--no-healthcheck` turns it off: no `Health` in `docker inspect`.

**Non-functional**

- Probe timeout below the interval; start-interval below the interval; start period at least 10 s; detection time (interval x retries) at most 30 s.
- The Kubernetes startup probe covers at least the start period at the same 1 s period; readiness uses the same period and timeout as the healthcheck; the manifest passes kubeconform.
- The image config Docker stores (nanoseconds) matches the golden computed from the Dockerfile.

## How it works

The runtime stage of the [Dockerfile](Dockerfile):

```dockerfile
FROM gcr.io/distroless/static-debian12:nonroot AS runtime
COPY --from=build /out/orders /orders
COPY --from=probe /out/probe /probe
USER 65532:65532
HEALTHCHECK --interval=5s --timeout=3s --start-period=30s --start-interval=1s --retries=3 \
  CMD ["/probe", "/healthz/ready"]
```

- `--interval=5s`: the next probe starts 5 s after the previous one finished, once the container is past its start period.
- `--timeout=3s`: a probe that takes longer counts as a failure (the probe's own HTTP timeout is 2 s, so it reports the reason first).
- `--start-period=30s` with `--start-interval=1s`: during the first 30 s probes run every second and failures do not count; the first success ends the start period.
- `--retries=3`: three consecutive failures make it `unhealthy`; one success makes it `healthy` again.
- Exec form: Docker runs the binary directly. A string form would need `/bin/sh`, which distroless does not have.

The probe's source is not inside the orders app's context, so it comes in as a named build context:

```dockerfile
FROM golang:1.27 AS probe
COPY --from=probe-src . .
```

```bash
docker build --build-context probe-src=docker/05-healthchecks/probe -f docker/05-healthchecks/Dockerfile apps/orders/go
```

The probe prints the status and up to 512 bytes of the body; Docker keeps the last five results in `State.Health.Log`, which is how the test finds `DB_DOWN`.

Kubernetes splits one healthcheck into three questions ([kubernetes-probes.yaml](kubernetes-probes.yaml)): `startupProbe` (30 x 1 s, the start period), `readinessProbe` (every 5 s, timeout 3 s, 3 failures: out of the Service) and `livenessProbe` on `/healthz/live` (restart the container). Liveness deliberately does not check the database: restarting every replica because PostgreSQL is down makes the outage worse.

## Run it

```bash
make image     # cdt-docker/orders-health:05
make watch     # starting ... starting healthy ... with a 5 s start-up delay
docker inspect --format '{{json .State.Health}}' <container>
make unit regression integration
```

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_healthcheck_rules.py](tests/unit/test_healthcheck_rules.py) | exec-form `HEALTHCHECK` using the probe with all five options; timing rules (timeout < interval, start-interval < interval, start period >= 10 s, detection <= 30 s); probe copied into the distroless stage; Kubernetes probes match the healthcheck; kubeconform passes; `go vet` of the probe |
| regression | [tests/regression/test_healthcheck_config.py](tests/regression/test_healthcheck_config.py) | the healthcheck as Docker stores it (`Test`, `Interval`, `Timeout`, `StartPeriod`, `StartInterval`, `Retries` in nanoseconds) against `golden/healthcheck_config.json` |
| integration | [tests/integration/test_healthcheck_states.py](tests/integration/test_healthcheck_states.py) | the built image's config equals the golden; slow start goes `starting` to `healthy` with `STARTING` failures logged; `--no-healthcheck`; a real PostgreSQL 17 outage gives `unhealthy`, `DB_DOWN`, a running container with RestartCount 0, and recovery |

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| `exec: "curl": executable file not found` or no `/bin/sh` | distroless has neither | a static probe binary, exec form |
| A slow-starting service is reported unhealthy and killed by an orchestrator that acts on it | start-up delay test: failures inside the start period are not counted | `--start-period` longer than the slowest start; `startupProbe` on Kubernetes |
| Everything restarts when the database blips | readiness depends on the database | check dependencies in readiness only; keep liveness to "the process works" |
| Healthy container that does not serve | a probe of `/` or of a port that is open before the app is ready | probe the readiness endpoint the app controls |
| `unhealthy` but nothing happens | outage test: RestartCount 0 | alert on it, or let Swarm, Compose `depends_on` or Kubernetes probes act |
| An outage is noticed late | each hanging probe adds its timeout to the interval (Docker never runs two at once), so 3 x (5 s + 2 s) here | a short timeout, below the interval (unit test), and cheap endpoints |

## Real-world notes

- Teams that run on Kubernetes often leave `HEALTHCHECK` out of the image so local and production behaviour do not drift; others keep it for Compose and CI. If you keep both, generate one from the other or test them together, as this lesson does.
- Health endpoints are part of the API: they must be cheap (no full database query on every probe at 1 s across 200 pods), unauthenticated on an internal port, and never cached by a proxy.
- Docker 25 added `--start-interval`; older engines ignore it and probe at the normal interval during the start period, which only delays `healthy`.
- Readiness 503 during the drain (lesson 04) and readiness 503 on `DB_DOWN` are the same mechanism: tell the load balancer to stop sending traffic without killing the process.
