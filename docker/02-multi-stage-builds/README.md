# Multi-stage builds: the orders service in Go, Java and Python, shipped without its toolchain

Author: Animesh Kumar Dubey

> Docker Engine 29 with BuildKit, `golang:1.27`, `maven:3.9.11-eclipse-temurin-21` (Java 21, Spring Boot 3.5), `python:3.13.18-slim-trixie`, `gcr.io/distroless/static-debian12:nonroot` and `base-debian12:nonroot`. From this folder: `make test`; `make images sizes` builds the three images and prints their sizes.

Builds on [01-layers-and-cache](../01-layers-and-cache/). Next: [03-minimal-nonroot-images](../03-minimal-nonroot-images/). Section index: [docker/](../). Related: [Spring Boot 3](https://github.com/ani27051982/engineering-tutorials/tree/main/spring/spring-boot/spring-boot-3) (the framework the Java version uses) and [auto-scaling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/auto-scaling) (a new node pulls the whole image before the first pod starts, so image size is scale-out latency).

![Three build stages (Go toolchain, Maven with Temurin 21 and jlink, Python slim with a venv) each copy only their output into a small runtime image; compilers, caches and tests are left behind](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  GB["golang:1.27<br/>go build, CGO off"] -->|COPY --from=build /out/orders| GR["distroless/static<br/>16.7 MB"]
  MB["maven + Temurin 21<br/>package, extract --layers"] -->|4 layer COPYs| JR["distroless/base + jlink JRE<br/>110.4 MB"]
  JL["jlink: 19 modules"] -->|COPY --from=jre /jre| JR
  PB["python slim<br/>venv /opt/venv"] -->|COPY --from=build /opt/venv| PR["python slim<br/>159.5 MB"]
```

## The problem

A Dockerfile with one `FROM golang:1.27` ships the compiler, the module cache, git and a full Debian userland next to an 11 MB binary. Measured as the sum of `docker history` layer sizes:

| Image | Single stage | Multi-stage | Budget in the test |
|---|---|---|---|
| Go orders | **1209.6 MB** (`golang:1.27` alone is 1003 MB) | **16.7 MB** (72x smaller) | 25 MB |
| Java orders | 554 MB for `maven:3.9.11-eclipse-temurin-21` before the app | **110.4 MB**: distroless base 24.9, jlink JRE 63.7, dependencies 21.0, loader 0.7, app 0.14 | 140 MB |
| Python orders | build tools and pip caches if built in place | **159.5 MB**: slim base 133.7, venv 25.7, code 0.04 | 180 MB |

Size is not vanity. Every node that runs the service pulls the image before the container starts, so a 1.2 GB image adds tens of seconds to every scale-out and every node replacement. Every extra package is also a CVE that scanners report and someone has to triage: the compiler, `git`, `curl` and a shell have no business in production.

## When to use it and when not to

**Use multi-stage builds** for anything compiled or with a build step: Go, Java, Rust, frontends, Python wheels with C extensions. Name the stages (`AS build`, `AS runtime`) so `--target` and `COPY --from` read well.

**Pick the runtime base by what the program needs at run time:** a static Go binary needs only CA certificates and `/etc/passwd` (`distroless/static`); a JVM needs glibc (`distroless/base`); CPython needs its interpreter and the same glibc as the stage that built the venv (here the same slim image in both stages).

**Do not** go distroless when the team debugs by `docker exec ... sh` and has no alternative yet (ephemeral debug containers, `kubectl debug`). Lesson 03 covers what to do instead.

## Requirements

**Functional**

- Each language has a build stage and a runtime stage; the runtime stage only copies from earlier stages and (for distroless) has no `RUN`.
- Every image serves the [orders contract](../../apps/orders/contract.md) (`/healthz/live`, `/healthz/ready`, `/version`, `/orders`, `/metrics`) and reports its language in `/version`.
- Java: Spring Boot layers are copied least-changed first (`dependencies`, `spring-boot-loader`, `snapshot-dependencies`, `application`), and the JRE is a `jlink` image of 14 requested modules (19 with their dependencies), without `jdk.compiler`.
- Python: the venv is built on the same base image the runtime uses, so compiled wheels match its glibc.

**Non-functional**

- Size budgets: Go under 25 MB, Java under 140 MB, Python under 180 MB; the single-stage Go image is at least 50x the multi-stage one.
- The Java code layer is under 1 MB and the dependency layer over 15 MB, so a code-only release pushes a few hundred KB.
- Every image runs as a numeric non-root user in exec form; the Go image has no shell.

## How it works

Go ([go/Dockerfile](go/Dockerfile)) compiles a static binary and copies only it:

```dockerfile
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/orders .
FROM gcr.io/distroless/static-debian12:nonroot AS runtime
COPY --from=build /out/orders /orders
```

`CGO_ENABLED=0` removes the libc dependency; `-s -w` drops the symbol table and DWARF debug data; `-trimpath` keeps local paths out of it.

Java ([java/Dockerfile](java/Dockerfile)) uses three stages. The build stage packages the jar and splits it with Spring Boot's own tool:

```dockerfile
RUN --mount=type=cache,target=/root/.m2 mvn -B -q -DskipTests package \
 && java -Djarmode=tools -jar target/orders.jar extract --layers --launcher --destination /out
```

A `jre` stage builds a runtime with only the modules the service uses (`jlink --add-modules java.base,...,jdk.unsupported --strip-debug --no-man-pages --no-header-files --compress=zip-6`), and the runtime stage copies the four layers in order of how often they change:

```dockerfile
COPY --from=build /out/dependencies/ ./
COPY --from=build /out/spring-boot-loader/ ./
COPY --from=build /out/snapshot-dependencies/ ./
COPY --from=build /out/application/ ./
ENTRYPOINT ["/opt/jre/bin/java", "-XX:MaxRAMPercentage=75", "-XX:+ExitOnOutOfMemoryError", "org.springframework.boot.loader.launch.JarLauncher"]
```

`MaxRAMPercentage=75` lets the heap use 75% of the container's memory limit; Java 21 reads the limit by itself but takes only 25% of it by default (128 MB instead of 384 MB with a 512 MB limit); `ExitOnOutOfMemoryError` makes an OOM a restart instead of a zombie JVM.

Python ([python/Dockerfile](python/Dockerfile)) installs into a venv in the build stage and copies the venv:

```dockerfile
RUN /opt/venv/bin/pip install --no-compile -r requirements.txt
...
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_VERSION=${VERSION}
```

pip's cache and anything a wheel needed to build stay in the build stage. pip itself does not: `python -m venv` puts a copy (13 MB) into the venv and the base image has one too. [go/Dockerfile.single-stage](go/Dockerfile.single-stage) is the counterexample the size test compares against.

## Run it

```bash
make images          # cdt-docker/orders-go:02, orders-java:02, orders-python:02 (built from apps/orders/<lang>)
make single-stage    # cdt-docker/orders-go:02-single
make sizes           # sum of docker history layers for each
make unit regression # offline rules and the stage graph golden
make integration     # build, measure, run, call the contract
```

Measured cold build steps: Go `go build` 14.1 s; Java `dependency:go-offline` 42.5 s (cached by the `.m2` cache mount afterwards), `package` 4.6 s, `jlink` 7.0 s; Python `pip install` 3 to 5 s.

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_multistage_dockerfiles.py](tests/unit/test_multistage_dockerfiles.py) | separate build and runtime stages; exact base tags; non-root user and exec form in the runtime; runtime copies only from earlier stages; no `RUN` in distroless; venv built on the runtime base; Java layer order, jlink module list and memory flags; `.dockerignore` keeps tests and build output out |
| regression | [tests/regression/test_multistage_stage_graph.py](tests/regression/test_multistage_stage_graph.py) | the stage graph of all four Dockerfiles (bases, `COPY --from` edges, the instruction list of every stage) against `golden/stage_graph.json` |
| integration | [tests/integration/test_multistage_images.py](tests/integration/test_multistage_images.py) | size budgets; single-stage Go at least 50x larger; every image serves the contract; Java code layer under 1 MB and dependency layer over 15 MB; Python code layer tiny; the jlink runtime has under 30 modules and no `jdk.compiler`; the Go image has no shell |

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| `exec /orders: no such file or directory` on distroless | a binary built with CGO needs libc, which `static` lacks | `CGO_ENABLED=0`, or use `distroless/base` |
| Python wheel fails to import in production | a venv built on another distribution or glibc | build the venv on the runtime's base (unit test enforces it) |
| `java.lang.NoClassDefFoundError: java/sql/...` at run time | a module missing from `jlink --add-modules` | run `jdeps --print-module-deps` on the jar, and the integration test calls every endpoint |
| JVM killed by the OOM killer instead of a clean OOM | heap plus metaspace, threads and buffers larger than the container limit (an `-Xmx` near the limit, or `MaxRAMPercentage` close to 100) | leave room (75% here), `-XX:+ExitOnOutOfMemoryError` |
| Every release pushes 100 MB | a fat jar in one layer | `extract --layers`: code layer 135 KB, dependencies reused |

## Real-world notes

- Many teams standardise on two or three base images (static, base with glibc, a language runtime) and rebuild them weekly; services then inherit patches by rebuilding, which is why lesson 08 pins bases by digest and updates them on purpose.
- Buildpacks and Jib produce layered Java images without a Dockerfile; the layering idea is the same, and so is the size.
- `jlink` saves about 109 MB: distroless base plus the JRE is 88.6 MB, `distroless/java21-debian12` 197.8 MB (lesson 03 compares the finished images), but every new library may need another module. Some teams prefer a vendor JRE image (`eclipse-temurin:21-jre`) and accept the size for the simplicity.
- Python images stay larger because the interpreter and its standard library are in the base. `distroless/python3` exists but pins you to Debian's Python version, not 3.13.
