# Minimal non-root images: no root, no shell, no writable disk, no capabilities, and the service still works

Author: Animesh Kumar Dubey

> Docker Engine 29, `python:3.13.18-slim-trixie`, `gcr.io/distroless/java21-debian12:nonroot`, the orders images of lesson 02. From this folder: `make test`; `make images run-hardened` runs the hardened Python image with the flags in [hardened.flags](hardened.flags).

Builds on [02-multi-stage-builds](../02-multi-stage-builds/). Next: [04-signals-and-graceful-shutdown](../04-signals-and-graceful-shutdown/). Section index: [docker/](../). Related: [stateless services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) (a service that writes nothing to its own disk is one you can run read-only). Kubernetes enforces the same settings with `securityContext` in [kubernetes/](../../kubernetes/).

![Image settings (numeric user, setuid bits removed, no shell) and runtime flags (read-only root, cap-drop ALL, no-new-privileges) all confine the orders process, which runs as uid 10001](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  subgraph image
    U["USER 10001:10001"]
    S["setuid bits removed"]
    N["distroless: no shell"]
  end
  subgraph flags[docker run]
    R["--read-only<br/>--tmpfs /tmp"]
    C["--cap-drop ALL"]
    P["no-new-privileges<br/>pids 256, memory 512m"]
  end
  image --> O(("orders<br/>uid 10001"))
  flags --> O
```

## The problem

By default a container runs as **root** (uid 0), with Docker's default set of **14 capabilities** (`CapEff 00000000a80425fb` in the stock Python image: `chown`, `dac_override`, `setuid`, `net_raw`, ...), a **writable root filesystem** and whatever the base image ships: the stock `python:3.13.18-slim-trixie` has **11 setuid binaries** (`su`, `passwd`, `mount`, `newgrp`, ...) and a shell.

None of that matters until someone finds a remote code execution in the app or one of its 14 dependencies. Then root inside the container plus a writable disk means the attacker can rewrite `orders/app.py` so the backdoor survives a restart, install tools with the shell, and use `CAP_NET_RAW` to sniff or spoof the pod network. A container escape through a kernel bug is also far easier from uid 0 with capabilities than from an unprivileged user with none.

## When to use it and when not to

**Always** run as a numeric non-root user and drop all capabilities: no web service needs them. Kubernetes `runAsNonRoot: true` can only verify a **numeric** `USER` (it cannot look up names in `/etc/passwd`), which is why the images use `10001:10001` and `65532:65532`, not `app`.

**Use `--read-only`** whenever the app writes only to known places; mount a size-limited `tmpfs` for those. **Use distroless** when you can debug without a shell in the image (`docker cp`, logs, metrics, an ephemeral debug container).

**Do not** add capabilities back to fix a permission error; fix the ownership. The exceptions are rare: binding to port 80 needed `NET_BIND_SERVICE` once, but Docker now lets every user bind low ports inside a container (it sets `net.ipv4.ip_unprivileged_port_start=0`); on a runtime that does not, listen on 8080, as here.

## Requirements

**Functional**

- All five images (lesson 02's Go, Java, Python, and this lesson's Python and distroless Java) serve the contract under `--read-only --tmpfs=/tmp --cap-drop=ALL --security-opt=no-new-privileges --pids-limit=256 --memory=512m`, and every process runs as the expected uid (`docker top`).
- `id` in the Python image prints `uid=10001(app) gid=10001(app) groups=10001(app)`.

**Non-functional**

- Effective capabilities are `0` with `--cap-drop=ALL` (and non-zero as root with defaults, to show the difference).
- The app user cannot modify its own code (`PermissionError`); with `--read-only` even root cannot (`Read-only file system`).
- No setuid or setgid binaries remain in the hardened Python image (11 in the stock one).
- The distroless images have no `/bin/sh`, `/bin/bash` or `/busybox/sh`.
- The Java image without a writable `/tmp` fails fast (exit 1, `Unable to create tempDir`) instead of misbehaving later.

## How it works

The hardened Python runtime ([python/Dockerfile](python/Dockerfile)) creates a fixed user and strips privilege escalation tools in one layer:

```dockerfile
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app \
 && find / -xdev -perm /6000 -type f -exec chmod a-s {} +
...
USER 10001:10001
```

The code is copied as root and never `chown`ed, so the app user can read it but not change it. The user has no home and no login shell.

The Java variant ([java/Dockerfile](java/Dockerfile)) uses `gcr.io/distroless/java21-debian12:nonroot`, which has a JRE, uid 65532 and nothing else; compare it with lesson 02's jlink image (110 MB against 220 MB, the integration test asserts at least 1.5x).

The runtime flags live in [hardened.flags](hardened.flags), one per line, so the tests, the Makefile and a reader use the same list:

```text
--read-only
--tmpfs=/tmp:rw,noexec,nosuid,size=64m
--cap-drop=ALL
--security-opt=no-new-privileges
--pids-limit=256
--memory=512m
```

`noexec` on `/tmp` means a dropped binary cannot be executed; `no-new-privileges` blocks setuid escalation even if a setuid binary were present; `pids-limit` stops a fork bomb; `memory` turns a leak into an OOM kill instead of a starved node.

Spring Boot's embedded Tomcat needs a work directory under `/tmp`; that is why the tmpfs is there and why the test removes it to show the failure.

## Run it

```bash
make images         # cdt-docker/orders-python:03 and orders-java:03
make run-hardened   # the Python image on 127.0.0.1:8080 with every flag in hardened.flags
docker run --rm --entrypoint id cdt-docker/orders-python:03
make unit regression integration
```

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_nonroot_rules.py](tests/unit/test_nonroot_rules.py) | every runtime stage ends with a numeric non-root `USER`; no `--chown`, `chmod 777`, `sudo` or `apt-get install` in any Dockerfile; the Python image creates uid 10001 and drops setuid bits; Java runtime is distroless; `hardened.flags` has every flag |
| regression | [tests/regression/test_nonroot_summary.py](tests/regression/test_nonroot_summary.py) | the hardened flags and, for each of the five images, base, user, entrypoint and number of `RUN`s in the runtime stage, against `golden/nonroot_summary.json` |
| integration | [tests/integration/test_nonroot_runtime.py](tests/integration/test_nonroot_runtime.py) | five images serve under the hardened flags with the right uid; Java without `/tmp` exits 1; `id` and `CapEff`; code not writable (non-root, and read-only as root); setuid binaries gone; no shell in distroless; distroless Java at least 1.5x the jlink image |

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| App crashes at start under `--read-only` | Java: `Unable to create tempDir`, exit 1 | mount a size-limited `tmpfs` where the app writes (`/tmp`), or point the app elsewhere |
| `container has runAsNonRoot and image has non-numeric user` in Kubernetes | named `USER app` | numeric `USER 10001:10001` |
| Permission denied on files the app must write | code `chown`ed to root | write to a volume or tmpfs, never to the image's code directory |
| Attacker persists a backdoor | writable root filesystem | `--read-only` (`readOnlyRootFilesystem: true`) |
| Privilege escalation through `su` or `passwd` | 11 setuid binaries in the stock slim image | remove the bits, set `no-new-privileges`, or use distroless |

## Real-world notes

- Kubernetes Pod Security Standards (`restricted` profile) require most of this: non-root, no privilege escalation, all capabilities dropped, a seccomp profile. Images built like these pass it without exceptions.
- Distroless images still contain CA certificates, `tzdata` and `/etc/passwd`; "no shell" is the part that changes how teams debug. `kubectl debug --image=busybox --target=<container>` attaches a shell that shares the process namespace without putting one in the image.
- Read-only root filesystems catch more than attackers: libraries that write caches or logs next to themselves fail loudly in staging instead of filling a disk in production. Python's `.pyc` files are the quiet exception: the interpreter skips them without an error when it cannot write (the images set `PYTHONDONTWRITEBYTECODE=1`, so it does not try).
- Rootless Docker or user namespaces add another layer: uid 0 in the container maps to an unprivileged uid on the host.
