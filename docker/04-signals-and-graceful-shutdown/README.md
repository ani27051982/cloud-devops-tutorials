# Signals and graceful shutdown: who is PID 1 decides whether `docker stop` drains or kills

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--docker-04-signals-and-graceful-shutdown.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)

Author: Animesh Kumar Dubey

> Docker Engine 29, `golang:1.27`, `busybox:1.37.0`, tini v0.19.0, `gcr.io/distroless/static-debian12:nonroot`, the orders services in Go, Java and Python. From this folder: `make test`; `make images stop-all` builds five start-up styles and stops each one.

Builds on [03-minimal-nonroot-images](../03-minimal-nonroot-images/). Next: [05-healthchecks](../05-healthchecks/). Section index: [docker/](../). Related: [graceful degradation](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/graceful-degradation) and [auto-scaling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/auto-scaling) (every scale-in and every deploy stops containers; without a drain each one drops requests). Kubernetes adds the endpoint-removal race in [kubernetes/03-probes-and-zero-downtime-rollouts](../../kubernetes/03-probes-and-zero-downtime-rollouts/).

![docker stop sends SIGTERM to PID 1; a shell running a pipeline ignores it and is killed after the grace period with exit 137, while the app itself or tini as PID 1 drains and exits 0 in 0.1 to 0.4 s](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
sequenceDiagram
  participant D as docker stop -t 10
  participant P as PID 1
  participant A as orders
  D->>P: SIGTERM
  alt exec form, exec in script, or tini
    P->>A: (is the app, or forwards)
    A->>A: ready 503, keep serving DRAIN_DELAY_SECONDS
    A->>A: finish in-flight requests (SHUTDOWN_GRACE_SECONDS)
    A-->>D: exit 0
  else sh -c 'orders | tee' or script without exec
    Note over P: the shell ignores SIGTERM as PID 1
    D->>P: SIGKILL after 10 s
    P-->>D: exit 137, requests cut
  end
```

## The problem

`docker stop` (and Kubernetes, and ECS) sends **SIGTERM to PID 1 only**, waits the grace period (10 s by default, `-t` here), then sends **SIGKILL**. The kernel gives PID 1 special treatment: a signal whose action is the default is **ignored** unless the process installed a handler. So:

| Start-up style ([Dockerfile](Dockerfile) target) | PID 1 | `docker stop -t 3` |
|---|---|---|
| `exec-form`: `ENTRYPOINT ["/orders"]` | `/orders` | **exit 0** after the drain |
| `script-exec`: script ending in `exec /orders "$@"` | `/orders` (the shell replaced itself) | **exit 0** |
| `tini`: `ENTRYPOINT ["/tini", "--", "/orders"]` | `tini`, which forwards SIGTERM | **exit 0** |
| `script-no-exec`: script ending in `/orders "$@"` | `/bin/sh /entrypoint.sh` | **exit 137 after 3 s**, no drain log |
| `shell-form`: `CMD /orders 2>&1 \| tee /tmp/orders.log` | `/bin/sh -c ...` | **exit 137 after 3 s** |

Exit 137 is 128 + 9 (SIGKILL). Every deploy and every scale-in then costs a full grace period per container (10 s by default, 30 s in Kubernetes) and cuts every in-flight request: a rolling deploy of 20 replicas waits 200 extra seconds and drops whatever each replica was serving. Database transactions are aborted mid-way and connection pools are never closed.

Measured with the default 0 s drain delay, `docker stop` to exit 0 takes **0.13 s** (Go), **0.20 s** (Java) and **0.34 s** (Python).

## When to use it and when not to

**Always** make the app PID 1 (exec form, or `exec` at the end of an entrypoint script) and handle SIGTERM in the app: stop advertising readiness, keep serving for a short drain, finish in-flight work, exit 0.

**Add an init** (`tini`, or `docker run --init`, or `shareProcessNamespace` in Kubernetes) when PID 1 spawns children it does not reap, or when the program has no SIGTERM handler and you cannot change it.

**Do not** use shell form for the main process. `CMD ["sh", "-c", "..."]` is the same thing written as JSON. If a shell is needed for set-up, end the script with `exec`.

## Requirements

**Functional**

- On SIGTERM the orders service (all three languages) turns `/healthz/ready` into `503 {"status":"DRAINING"}`, keeps `/healthz/live` at 200, keeps serving for `DRAIN_DELAY_SECONDS`, waits up to `SHUTDOWN_GRACE_SECONDS` for in-flight requests and exits 0, logging `shutdown started` and `shutdown complete`.
- If requests are still running when the grace period ends it logs `shutdown timed out` and exits 1.
- `pid1_check.py` names PID 1 for every stage of any Dockerfile and says whether SIGTERM reaches the app.

**Non-functional**

- Good variants exit 0 between 1 and 6 s with a 1 s drain; bad variants exit 137 after at least the full grace period.
- A 1.5 s request started before SIGTERM completes with 200 during a 2 s drain.
- The tini download is verified with `ADD --checksum=sha256:...`.

## How it works

The only difference between the good and the bad script is one word ([Dockerfile](Dockerfile)):

```dockerfile
COPY --chmod=755 <<'EOF' /entrypoint.sh
#!/bin/sh
set -e
echo "preparing orders ${APP_VERSION:-dev}"
exec /orders "$@"
EOF
```

Without `exec`, `sh` forks `/orders` as a child, stays PID 1, and never forwards the signal. With it, the shell process becomes `/orders`. The integration test reads the process table (`docker top`): `["/orders"]` versus `["/bin/sh /entrypoint.sh", "/orders"]`.

Shell form is subtler. busybox `sh -c "/orders"` execs the last command of the line, so on Alpine and busybox images it works by accident; the pipe to `tee` forces the shell to stay. dash, which is `/bin/sh` on Debian and Ubuntu images, never does this: on `python:3.13.18-slim-trixie` a plain `CMD python -m orders` leaves `sh -c` as PID 1 and ends in 137. So `pid1_check.py` answers "maybe" for a shell form without `exec`, "yes" when its last command starts with `exec`, and "NO" when a pipe, a trap or `&` keeps the shell in every case. It reads `["sh", "-c", "..."]` the same way, and also says "maybe" for a script it cannot see because the Dockerfile copies it from a file.

tini is a static init of under 1 MB that forwards signals to its child and reaps zombies:

```dockerfile
ADD --checksum=sha256:c5b0666b4cb676901f90dfcb37106783c5fe2077b04590973b885950611b30ee --chmod=755 \
    https://github.com/krallin/tini/releases/download/v0.19.0/tini-static-amd64 /tini
ENTRYPOINT ["/tini", "--", "/orders"]
```

The app side is in each language: Go uses `signal.Notify` on SIGTERM and SIGINT; Python overrides uvicorn's signal capture so the drain runs before the server stops; Java installs `sun.misc.Signal` handlers because the JVM's default SIGTERM path exits 143 without a drain. All three follow the same [contract](../../apps/orders/contract.md):

```text
On SIGTERM: readiness turns 503, the service keeps serving for DRAIN_DELAY_SECONDS,
then waits at most SHUTDOWN_GRACE_SECONDS for in-flight requests, then exits 0 (1 if it had to give up).
```

The drain delay exists for load balancers: they notice the 503 (or, in Kubernetes, the endpoint removal) a few seconds later, and requests that arrive in that window must still be served.

`docker run --init` shows the same thing for a program without a handler: busybox `sleep 300` as PID 1 ignores SIGTERM (137 after the timeout), under Docker's bundled tini it dies at once with 143 (128 + 15).

## Run it

```bash
make images       # cdt-docker/orders-go:04-<variant> for the five variants
make stop-all     # exit code and time of docker stop -t 3 for each
make lint         # pid1_check.py over every Dockerfile in docker/ (exits 1: two variants are bad on purpose)
docker run -d --name drain -e DRAIN_DELAY_SECONDS=5 -p 127.0.0.1:8080:8080 cdt-docker/orders-go:04-exec-form
docker stop drain & sleep 1; curl -s localhost:8080/healthz/ready; wait; docker logs drain; docker rm drain
```

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_signals_pid1.py](tests/unit/test_signals_pid1.py) | `pid1_check` verdicts for exec form, shell form (lone command, `exec`, pipe, trap), `&&` chains, `["sh", "-c", ...]`, scripts with and without `exec` or copied from a file, tini and dumb-init, several `ENTRYPOINT`s; the lesson's five targets get the expected verdicts; the last stage is the good one; the tini `ADD` has a checksum; heredoc scripts are parsed |
| regression | [tests/regression/test_signals_verdicts.py](tests/regression/test_signals_verdicts.py) | PID 1 and verdict for every stage of every Dockerfile in `docker/` against `golden/pid1_verdicts.json`: a new lesson with a shell-form entrypoint shows up in review |
| integration | [tests/integration/test_signals_shutdown.py](tests/integration/test_signals_shutdown.py) | exit 0 with drain logs for exec form, script with `exec` and tini; exit 137 after the timeout for shell form and script without `exec`; the process table of each variant; a request in flight finishes during the drain while readiness is 503 and liveness 200; grace too short exits 1; Go, Java and Python all exit 0; `sleep` needs `--init`; the same shell-form line is PID 1 itself under busybox and a child of `sh` under dash |

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| Every deploy takes the full grace period per pod | `shell-form`, `script-no-exec`: 137 after the timeout | exec form, or `exec` in the script |
| 502s during deploys although the app drains | the load balancer still sends traffic after the app stopped listening | a drain delay longer than the load balancer's health-check interval (readiness 503 first) |
| Shutdown hangs, then SIGKILL | a request longer than the grace period | `SHUTDOWN_GRACE_SECONDS` below the platform's grace period (`terminationGracePeriodSeconds`), and timeouts on slow work; the app exits 1 so it is visible |
| Zombie processes pile up | PID 1 spawns children (a health-check script, a worker) and never `wait`s | tini or `--init` |
| JVM exits 143 without draining | default `Runtime` shutdown on SIGTERM | handle the signal (as the Java orders service does) or use Spring's `server.shutdown=graceful` plus a pre-stop delay |

## Real-world notes

- Kubernetes sends SIGTERM and removes the pod from endpoints **at the same time**; kube-proxy and ingress controllers learn about it a few seconds later. That is why teams add a `preStop` sleep or a drain delay of 5 to 15 s, and keep `terminationGracePeriodSeconds` above drain plus the longest request.
- `STOPSIGNAL` changes the signal (nginx wants `SIGQUIT` for a graceful stop); the exec-form target sets `SIGTERM` explicitly to document the choice.
- Exit codes matter to the platform: 0 is a clean stop, 1 a reported failure, 137 means killed (often an OOM kill outside a deploy), 143 means terminated by SIGTERM without a handler.
- tini's static binary in this Dockerfile is amd64 only; a multi-arch image would download the right one per `TARGETARCH` (lesson 07) or rely on `docker run --init` / the platform's init.
