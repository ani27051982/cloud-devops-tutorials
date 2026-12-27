# BuildKit cache mounts, build secrets and multi-arch: fast rebuilds, a token found in 0 places, one build for amd64 and arm64

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--docker-07-buildkit-cache-and-secrets.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)

Author: Animesh Kumar Dubey

> Docker Engine 29 with BuildKit and buildx, `python:3.13.18-slim-trixie`, `golang:1.27`, `busybox:1.37.0`, `gcr.io/distroless/static-debian12:nonroot`; QEMU (`docker/setup-qemu-action@v3`) in CI for the arm64 run. From this folder: `make test`; `make image leaky multiarch` runs the three demos.

Builds on [01-layers-and-cache](../01-layers-and-cache/) and [02-multi-stage-builds](../02-multi-stage-builds/). Next: [08-tags-digests-and-registries](../08-tags-digests-and-registries/). Section index: [docker/](../). Related: [caching](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/caching) (a cache mount is a cache in front of a package index, with the same invalidation questions). CI builds and pushes images in [cicd/05-build-scan-push](../../cicd/05-build-scan-push/).

![A build secret is mounted as a tmpfs into one RUN and the pip cache persists between builds, so orders-python:07 contains the token in 0 places; a build arg is recorded in history, a layer and the config of leaky:07; a cross-compile stage running on the build platform produces an OCI index for linux/amd64 and linux/arm64](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  S["--secret id=index_token<br/>(file outside the context)"] -->|tmpfs, one RUN| R["RUN --mount=type=secret<br/>--mount=type=cache"]
  K[("pip cache<br/>/root/.cache/pip")] <-->|kept between builds| R
  R --> I["orders-python:07<br/>token in 0 places"]
  A["--build-arg INDEX_TOKEN"] --> L["leaky:07<br/>history, ENV, deleted .netrc"]
  G["golang:1.27 on $BUILDPLATFORM"] -->|GOARCH=amd64| X["OCI index"]
  G -->|GOARCH=arm64| X
```

## The problem

Three things every serious image build needs, and the obvious way to do each is wrong:

**Private dependencies need a token.** `--build-arg TOKEN=...` looks temporary but is recorded in `docker history` (`RUN |1 INDEX_TOKEN=... /bin/sh -c ...`) and in any `ENV`; writing it to a file and deleting it in the next layer leaves it in the earlier layer. The lesson's `leaky:07` image, saved with `docker save` and scanned, has the token in the **config blob** (history and environment) and in **`/root/.netrc` of a layer**, although `test -e /root/.netrc` in the running container says the file does not exist. Anyone who can pull the image has the token.

**Rebuilds download everything again.** Lesson 01 keeps the install layer cached while `requirements.txt` is unchanged, but the first change to it re-downloads all 14 wheels, and a `go.mod` change re-fetches 25 module files from proxy.golang.org. A cache mount keeps pip's and Go's caches **between builds but out of the image**: after a requirements change pip prints `Using cached` for every wheel, and `go mod download -x` prints no `# get https://...` lines at all.

**Production runs on arm64 too** (Graviton, Ampere, Apple silicon laptops). Building the arm64 image under QEMU emulation runs every compiler instruction through an emulator and is many times slower. Go cross-compiles natively: the build stage runs on the builder's own CPU and only the output differs. One `buildx build --platform linux/amd64,linux/arm64` took **29 s** here and produced one OCI index with both images.

## When to use it and when not to

**Use secret mounts** for every credential a build needs: package index tokens, `~/.npmrc`, cloud credentials for fetching artefacts. Use `ssh` mounts (`--mount=type=ssh`) for private git repositories.

**Use cache mounts** for package manager caches (pip, npm, Maven `~/.m2`, Go modules and build cache, apt with `sharing=locked`). They speed up warm builders; in CI they help only if the builder persists or the cache is exported.

**Cross-compile** when the toolchain can (Go, Rust, Java bytecode, most JavaScript). **Fall back to QEMU** when a build step must run on the target architecture (native wheels, `apt-get install` in the final stage), and accept the time.

**Do not** use `--no-cache` to "clean up" a cache mount problem: BuildKit then also starts with empty cache mounts. Use `docker builder prune --filter type=exec.cachemount` instead.

## Requirements

**Functional**

- [Dockerfile](Dockerfile): the install step mounts the secret `index_token` (`required=true`, exposed as `$INDEX_TOKEN`) and a cache at `/root/.cache/pip`; the runtime stage never mounts it.
- Without `--secret` the build fails: `secret index_token: not found`.
- [Dockerfile.leaky](Dockerfile.leaky) shows three leaks (build arg in history, deleted file in a layer, `ENV`); BuildKit's own `SecretsUsedInArgOrEnv` check warns but the build succeeds.
- [Dockerfile.multiarch](Dockerfile.multiarch) builds on `$BUILDPLATFORM` with `GOOS`/`GOARCH` from `TARGETOS`/`TARGETARCH`, and the final stage has no `RUN`.
- [scan_image.py](scan_image.py) finds a string in the config, manifests and every file of every layer of a `docker save` archive. It also undoes JSON's escapes (Docker stores a token `a&b` as `a\u0026b` in the config), and exits 2 on a zstd-compressed layer, which it cannot read, instead of calling the image clean.

**Non-functional**

- The good image: the token is in no `docker history` line, not in the config, and in 0 places of the saved archive; the build log shows only its length (`index token present: 34 bytes` for the test's random token).
- A requirements change after a warm build: `Using cached` for at least every pinned wheel. A `go.mod` change: the `go mod download` step runs and fetches nothing.
- The OCI index holds exactly `linux/amd64` and `linux/arm64` (plus attestations), each with a binary for its own CPU (ELF machine 62 and 183); with QEMU registered, the arm64 binary serves `/version`.

## How it works

The secret and the cache are mounts on one `RUN` ([Dockerfile](Dockerfile)):

```dockerfile
RUN --mount=type=secret,id=index_token,env=INDEX_TOKEN,required=true \
    --mount=type=cache,target=/root/.cache/pip,sharing=locked \
    echo "index token present: ${#INDEX_TOKEN} bytes" \
 && /opt/venv/bin/pip install --no-compile -r requirements.txt
```

```bash
printf '%s' "$INDEX_TOKEN" > /tmp/index_token
docker build --secret id=index_token,src=/tmp/index_token -f docker/07-buildkit-cache-and-secrets/Dockerfile apps/orders/python
```

The secret exists as a file on a tmpfs (and, with `env=`, as a variable) for that `RUN` only; it is not part of the layer and **not part of the cache key**, so changing the token does not rebuild the step (and a cached step does not need the secret). With a real private index the `RUN` would add `--extra-index-url "https://__token__:${INDEX_TOKEN}@pkgs.example.com/simple"`; this repository uses public PyPI, so the step only proves the value arrived.

The cache mount keeps `/root/.cache/pip` in BuildKit's storage, keyed by its target path. `sharing=locked` serialises parallel builds that use it. pip's cache no longer needs `PIP_NO_CACHE_DIR`: the cache is never in a layer.

What not to do ([Dockerfile.leaky](Dockerfile.leaky)):

```dockerfile
ARG INDEX_TOKEN
RUN echo "index token present: ${#INDEX_TOKEN} bytes"
COPY <<EOF /root/.netrc
machine pkgs.example.com login __token__ password ${INDEX_TOKEN}
EOF
RUN rm /root/.netrc
ENV INDEX_TOKEN=${INDEX_TOKEN}
```

Multi-arch ([Dockerfile.multiarch](Dockerfile.multiarch)):

```dockerfile
FROM --platform=$BUILDPLATFORM golang:1.27 AS build
ARG TARGETOS TARGETARCH
RUN --mount=type=cache,target=/go/pkg/mod go mod download -x
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/orders .
FROM gcr.io/distroless/static-debian12:nonroot AS runtime
COPY --from=build /out/orders /orders
```

`--platform=$BUILDPLATFORM` pins the build stage to the builder's CPU; BuildKit runs it once per target with different `TARGETARCH` values. The runtime stage is pulled per platform but executes nothing, so no emulation is needed.

```bash
docker buildx build --platform linux/amd64,linux/arm64 -f docker/07-buildkit-cache-and-secrets/Dockerfile.multiarch \
  --output type=oci,dest=orders-multiarch.tar apps/orders/go
```

The classic Docker image store cannot hold a multi-platform image; with the containerd image store (Docker 29's default for new installs) the default builder can, otherwise the test creates a `docker-container` builder for the build and removes it.

## Run it

```bash
make image                    # with TOKEN=dummy-token-for-the-demo; the log prints only its length
make leaky                    # build the wrong way, docker save, scan: 2 places
make multiarch                # /tmp/cdt-docker-07/orders-multiarch.tar
docker history --no-trunc cdt-docker/leaky:07 | grep INDEX_TOKEN
make unit regression integration
```

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_buildkit_rules.py](tests/unit/test_buildkit_rules.py) | no secret-named `ARG`/`ENV` and no secret written by `COPY` in the good Dockerfile, three leaks found in the leaky one; secret and cache mounts on the install step with the exact options; runtime stage never sees the secret; cross-compile stage on `$BUILDPLATFORM` with `TARGETOS`/`TARGETARCH` and no `RUN` in the final stage; bases pinned and exec form; `scan_image.py` finds a token in a deleted file and in a config blob ([test_scan_image_cli.py](tests/unit/test_scan_image_cli.py): also one that JSON escapes, and exit 2 for a layer it cannot unpack) |
| regression | [tests/regression/test_buildkit_mount_plan.py](tests/regression/test_buildkit_mount_plan.py) | every `RUN --mount` and every `ARG`/`ENV` name per stage of the three Dockerfiles against `golden/mount_plan.json` |
| integration | [tests/integration/test_buildkit_secrets_cache_multiarch.py](tests/integration/test_buildkit_secrets_cache_multiarch.py) | a random token is in no history line, config or layer of the good image; the `RUN` saw it (length logged, value never); the build fails without it; the leaky image exposes it in history, `ENV`, a layer's `.netrc` and the config while the file looks deleted, with the `SecretsUsedInArgOrEnv` warning; pip `Using cached` and zero Go module fetches after a manifest change; the OCI index has exactly amd64 and arm64 with matching ELF binaries; the arm64 binary serves `/version` under QEMU |

The QEMU test is skipped when no `qemu-aarch64` binfmt handler is registered (a laptop without it); CI registers one with `docker/setup-qemu-action@v3`.

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| A token is pulled along with the image | `leaky:07`: history, config, a layer | `--mount=type=secret`; rotate any token that was ever a build arg |
| "I deleted the file" | `rm` in a later layer; the earlier layer keeps it | never write secrets in a layer; squash is not a fix (history and caches keep copies) |
| Build passes locally, fails in CI with `secret ... not found` | `required=true` | pass `--secret` (in Actions: the `secrets:` input of `docker/build-push-action`) |
| Every CI build downloads all dependencies | cache mounts are per builder; a fresh runner starts empty | persist the builder, or export the cache (`--cache-to type=gha` / `type=registry`) |
| arm64 build takes 20 minutes | the build stage runs under QEMU | `FROM --platform=$BUILDPLATFORM` and cross-compile |
| `exec format error` on arm64 nodes | an amd64-only image (or an amd64 binary like lesson 04's tini) | build both platforms; check the index lists them |

## Real-world notes

- Secret scanners (and BuildKit's own build checks) catch `ARG`/`ENV` names like `TOKEN` or `PASSWORD`; they do not catch a token written to a file, which is why the integration test scans the saved archive.
- In GitHub Actions, `docker/build-push-action` takes `secrets: |` and `secret-files:` and passes them as BuildKit secrets; with `cache-from: type=gha` and `cache-to: type=gha,mode=max` layers survive between runs (cache mounts do not, unless a builder is reused).
- Multi-arch images double the build and push time but let one tag run on both CPU families; many teams build arm64 only for images that actually run there.
- Cache mounts are shared by target path across all builds on a builder: two projects that mount `/root/.cache/pip` share it. Add `id=<project>` when that is not wanted.
