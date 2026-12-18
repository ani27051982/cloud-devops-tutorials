# Docker: building, hardening, stopping, composing and shipping the orders service in Go, Java and Python

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--docker-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--apps-orders-python.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--apps-orders-java.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)

Author: Animesh Kumar Dubey

> Docker Engine 29 with BuildKit and buildx, Docker Compose v2, Go 1.27, Java 21 (Temurin, Spring Boot 3.5, Maven 3.9.11), Python 3.13, PostgreSQL 17.12, `registry:3.1.4`, distroless Debian 12. Every lesson builds an image of the orders service ([apps/orders](../apps/orders/contract.md), one contract in three languages). Run one lesson with `make test` inside its folder, or the whole section from the repository root with `make test SECTION=docker`. CI: [.github/workflows/docker.yml](../.github/workflows/docker.yml).

| # | Lesson | What it proves |
|---|---|---|
| 01 | [layers-and-cache](01-layers-and-cache/) | Copying `requirements.txt` before the code and declaring `ARG VERSION` last turns a code-change rebuild from 7.0 s (dependencies reinstalled) into 0.33 s (one `COPY` re-run); a new version and a `.dockerignore`d change bust nothing |
| 02 | [multi-stage-builds](02-multi-stage-builds/) | Go 16.7 MB on distroless/static (single stage: 1209.6 MB), Java 110.4 MB with a jlink JRE and Spring Boot layers (code layer 135 KB), Python 159.5 MB with a venv copied into slim; all three serve the contract |
| 03 | [minimal-nonroot-images](03-minimal-nonroot-images/) | Five images serve as non-root under `--read-only --cap-drop=ALL --security-opt=no-new-privileges`; `CapEff` is 0, code is not writable, the 11 setuid binaries of the stock image are gone, distroless has no shell, Java fails fast without a writable `/tmp` |
| 04 | [signals-and-graceful-shutdown](04-signals-and-graceful-shutdown/) | Exec form, `exec` in a script and tini exit 0 after draining (a request in flight completes); shell form and a script without `exec` are SIGKILLed (137) after the grace period; Go, Java and Python all drain; `pid1_check.py` predicts it for every Dockerfile |
| 05 | [healthchecks](05-healthchecks/) | A 5.9 MB static probe gives a shell-less image a `HEALTHCHECK`: `starting` to `healthy` through a slow start, `unhealthy` with `DB_DOWN` during a PostgreSQL outage (still running, never restarted), and back; the Kubernetes probes say the same |
| 06 | [compose-local-stack](06-compose-local-stack/) | `docker compose up --wait` starts orders only after PostgreSQL 17 is healthy; an order survives restart and down/up in a named volume; env files, localhost-only ports, profiles for psql and the Java and Python versions |
| 07 | [buildkit-cache-and-secrets](07-buildkit-cache-and-secrets/) | A build secret reaches one `RUN` and is in 0 places of the saved image (a build arg leaks into history, config and a "deleted" file); cache mounts make pip and Go rebuilds download nothing; one buildx build produces an OCI index for amd64 and arm64 |
| 08 | [tags-digests-and-registries](08-tags-digests-and-registries/) | On a real `registry:3`, `stable` moves from release 1.0.0 to 2.0.0 while the old digest still pulls and runs 1.0.0; the digest is the SHA-256 of the manifest bytes; `tag@digest` follows the digest; deletes are refused |

## Test levels

| Level | Needs | Runs in CI job |
|---|---|---|
| unit | Python only; `go` for 05's probe, kubeconform for 05's manifest, `docker compose` for 06's config check | `checks` |
| regression | Python only | `checks` |
| integration | Docker with BuildKit and buildx, Compose; QEMU for 07's arm64 run (skipped without it) | `integration` |

The Python and Java orders services have their own unit tests (`pytest` in [apps/orders/python](../apps/orders/python/), `mvn -B test` in [apps/orders/java](../apps/orders/java/)); the workflow's `apps` job runs both (the Go service's `go test` runs in the foundation workflow).

## Images and tags

Lessons build images named `cdt-docker/orders-<lang>:<lesson>` (for example `cdt-docker/orders-java:02`) so they never overwrite the shared `orders:dev`. The integration tests build the three lesson-02 images once per run and reuse them in lessons 03, 04 and 06. Every base image is pinned to an exact tag; lesson 08's regression golden is the inventory of all of them.

Shared helpers for this section are in [_lib/dockerlib.py](_lib/dockerlib.py): a Dockerfile parser (instructions, stages, heredocs), `docker build` with plain progress and a parser for its cache hits, `docker history` sizes, health-status polling and `docker stop` timing.

## Measuring sizes

`docker image inspect --format '{{.Size}}'` reports different numbers on the classic image store and the containerd image store (which counts compressed and unpacked content). The lessons sum the layer sizes from `docker history` instead, which is the same on both.
