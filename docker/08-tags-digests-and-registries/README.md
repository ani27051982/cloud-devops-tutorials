# Tags, digests and registries: push to a real registry, move a tag, and pull the old release by digest

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--docker-08-tags-digests-and-registries.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)

Author: Animesh Kumar Dubey

> Docker Engine 29, `registry:3.1.4` (CNCF Distribution), the Go orders image, Python 3.13 for [pin.py](pin.py). From this folder: `make test`; `make registry release V=1.0.0 pin` runs the flow by hand.

Builds on [02-multi-stage-builds](../02-multi-stage-builds/) (the image) and [07-buildkit-cache-and-secrets](../07-buildkit-cache-and-secrets/) (manifest lists). Last lesson of the section; index: [docker/](../). CI pushes and promotes images by digest in [cicd/05-build-scan-push](../../cicd/05-build-scan-push/) and [cicd/06-progressive-delivery](../../cicd/06-progressive-delivery/).

![Version tags 1.0.0 and 2.0.0 each point at one manifest digest; the stable tag moved from digest D1 to D2; a consumer that pulls repo:tag@sha256 gets exactly that manifest while one that pulls repo:stable gets whatever was pushed last](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  T1["orders:1.0.0"] --> D1["sha256:D1<br/>VERSION 1.0.0"]
  T2["orders:2.0.0"] --> D2["sha256:D2<br/>VERSION 2.0.0"]
  S["orders:stable"] -. "was" .-> D1
  S -->|now| D2
  P["orders:stable@sha256:D1"] -->|digest wins| D1
```

## The problem

A tag is a **mutable pointer**. `orders:stable`, `python:3.13` and even `orders:1.0.0` mean whatever was pushed under that name last. In the integration test, `stable` points at release 1.0.0, then a second push moves it to 2.0.0: every host that pulls `stable` from then on runs different code, with no change to any deployment file. Base images move the same way: `golang:1.27` gets a new digest with every patch release and every Debian security update, so the same Dockerfile builds different images on Monday and Friday.

A **digest** (`sha256:...`) is the SHA-256 of the manifest bytes, so it can only ever name one manifest, which names its layers by their own digests. The test downloads the manifest of release 1.0.0 **after** `stable` moved, hashes it, and gets the same digest the push reported; pulling by that digest still runs `"version": "1.0.0"`.

What goes wrong without digests: a rollback to "the previous tag" deploys a rebuilt image; two replicas of one Deployment run different builds because one node pulled before the tag moved and one after; an audit cannot say which bytes ran last Tuesday.

## When to use it and when not to

**Deploy by digest** (or `tag@digest`): Kubernetes manifests, Helm values, Compose files in production, Terraform task definitions. CI resolves the digest after the push and writes it into the deployment.

**Pin base images by `tag@digest`** in Dockerfiles that must rebuild identically ([Dockerfile.pinned](Dockerfile.pinned)), and let a bot (Renovate, Dependabot) open a pull request when the tag moves, so updates are reviewed and tested instead of silent.

**Keep human tags** for people and promotion: `1.0.0` for a release, `stable`/`prod` as a moving pointer, the git SHA for traceability. Make version tags immutable in the registry if it supports it (ECR, Artifact Registry, Harbor do).

**Do not** pin a development `compose.yaml` or a tutorial to digests that nobody updates: you freeze the security fixes out. This repository pins exact tags everywhere and digests only in this lesson's example.

## Requirements

**Functional**

- A `registry:3.1.4` on a random localhost port (Docker allows plain HTTP to localhost) with deletes turned off.
- Releases 1.0.0 and 2.0.0 are pushed as `:1.0.0`, `:2.0.0` and `:stable`; `stable` moves from the first digest to the second; `/v2/orders/tags/list` lists exactly the three tags.
- After removing every local copy, `docker pull repo@D1` runs version 1.0.0 and `repo:stable` runs 2.0.0; `repo:2.0.0@D1` runs 1.0.0 (the digest wins over the tag).
- `pin.py` parses references the way Docker does (`busybox` is `docker.io/library/busybox:latest`), resolves a tag's digest with one `HEAD` request, verifies a manifest's hash, and lists references in files that are pinned by tag only.
- [Dockerfile.pinned](Dockerfile.pinned) builds the orders image from `golang:1.27@sha256:...` and `distroless/static-debian12:nonroot@sha256:...`.

**Non-functional**

- The digest `docker push` reports equals the registry's `Docker-Content-Digest` header and the SHA-256 of the manifest bytes.
- `DELETE /v2/orders/manifests/<digest>` returns 405, and the digest still resolves afterwards.
- No image reference anywhere in `docker/` relies on an implicit `:latest`; the regression golden lists every image the section uses and whether it is digest-pinned.

## How it works

The flow the integration test runs, by hand:

```bash
docker run -d --name cdt-registry -p 127.0.0.1:5000:5000 -e REGISTRY_STORAGE_DELETE_ENABLED=false registry:3.1.4
docker build -f docker/08-tags-digests-and-registries/Dockerfile.pinned --build-arg VERSION=1.0.0 -t localhost:5000/orders:1.0.0 apps/orders/go
docker push localhost:5000/orders:1.0.0          # ... digest: sha256:D1
docker tag localhost:5000/orders:1.0.0 localhost:5000/orders:stable && docker push localhost:5000/orders:stable
python3 docker/08-tags-digests-and-registries/pin.py pin localhost:5000/orders:stable
# localhost:5000/orders:stable@sha256:D1
```

`pin.py digest` asks the registry with the HTTP API every client uses ([pin.py](pin.py)):

```python
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])
...
req = urllib.request.Request(_url(r, r["digest"] or r["tag"]), method="HEAD", headers={"Accept": ACCEPT})
```

Accepting every manifest type matters: Docker 29 pushes an OCI **index** (the image plus a provenance attestation); a client that only accepts a single-platform manifest may get a converted document with a different digest.

`verify` is the definition of content addressing in three lines:

```python
_, body, header = manifest(ref)
actual = "sha256:" + hashlib.sha256(body).hexdigest()
if actual != wanted: raise ValueError(...)
```

The pinned Dockerfile keeps the tag for people and the digest for Docker:

```dockerfile
FROM golang:1.27@sha256:69a66737734b5ce5a8fd0d5f4a6f2cfa052d4c5771d9617947b0603680551deb AS build
FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab AS runtime
```

When both are given, Docker resolves the digest and ignores the tag; the test proves it with `orders:2.0.0@D1`, which runs 1.0.0.

`registry:3`'s built-in config turns deletes **on** (`storage.delete.enabled: true`); the tests and the Makefile turn them off with `REGISTRY_STORAGE_DELETE_ENABLED=false`, as production registries usually are. A digest is immutable either way (the same name can never mean other bytes), but only a registry without deletes (or with retention rules you control) keeps it available.

## Run it

```bash
make registry                 # localhost:5000
make release V=1.0.0          # build, push :1.0.0, move :stable
make pin                      # localhost:5000/orders:stable@sha256:...
make release V=2.0.0 pin      # stable moved
docker pull localhost:5000/orders@<first digest>   # still 1.0.0
make check                    # every FROM/image: in docker/ that is pinned by tag only
make registry-down
make unit regression integration
```

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_image_references.py](tests/unit/test_image_references.py) | reference parsing for ten shapes (Docker Hub short names, `library/`, ports, `localhost`, nested paths, `__` and `--` in names, `tag@digest`); bad references rejected; http for local registries, https otherwise; `find_refs` skips stage names, `scratch` and `${VARS}`, but not the image in `FROM postgres AS postgres`; `Dockerfile.pinned` has only `tag@digest` bases; `check` exit codes |
| regression | [tests/regression/test_section_image_pins.py](tests/regression/test_section_image_pins.py) | the image inventory of the whole section (every resolved reference, the files that use it by tag only and by tag and digest), no implicit `:latest`, against `golden/image_inventory.json` |
| integration | [tests/integration/test_registry_tags_digests.py](tests/integration/test_registry_tags_digests.py) | push digests equal what the registry serves; `stable` moved while version tags did not; tags list; digest equals the SHA-256 of the manifest bytes; after deleting local copies, pull by old digest runs 1.0.0 and by tag 2.0.0; `pin` output; `DELETE` is 405 with deletes off; `tag@digest` follows the digest; `Dockerfile.pinned` builds and serves |

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| A deploy changes code without a change to the deployment | `stable` moved from D1 to D2 | deploy `repo@sha256:...`; promote by re-tagging a digest, not by rebuilding |
| Rollback deploys something new | `:1.0.0` was overwritten by a rebuild | immutable version tags in the registry; roll back to a recorded digest |
| Replicas run different builds | nodes pulled a moving tag at different times (`imagePullPolicy: Always` plus a tag) | digests in the pod spec |
| `manifest unknown` for a digest that used to work | deletes or retention removed it | deletes off for release repositories; retention that keeps deployed digests |
| Base image changes silently | `golang:1.27` moves on every patch | `tag@digest` plus an update bot |
| `http: server gave HTTP response to HTTPS client` | a registry other than localhost without TLS | TLS on the registry (or `insecure-registries` for a lab only) |

## Real-world notes

- A common pipeline: build once, push `repo:<git-sha>`, read the digest from the push, scan and sign **the digest** (cosign signatures are attached to digests), deploy the digest to staging, then promote the same digest to production. Nothing is rebuilt between environments.
- Kubernetes records the resolved digest in `status.containerStatuses[].imageID` even when the spec uses a tag, which helps an audit but not a rollback.
- Multi-platform images have one digest for the index and one per platform; pin the index digest so each node still picks its own architecture.
- Registry storage grows with every pushed digest. Garbage collection (`registry garbage-collect`) only frees blobs that no manifest references, and only after manifests are deleted, which is why release and scratch repositories usually get different retention rules.
