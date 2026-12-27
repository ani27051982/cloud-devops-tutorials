# Layers and cache: the same image, rebuilt in 0.3 s instead of 7 s after a code change

Author: Animesh Kumar Dubey

> Docker Engine 29 with BuildKit, `python:3.13.18-slim-trixie`, the Python orders service ([apps/orders/python](../../apps/orders/python/)). From this folder: `make test`; `make slow` and `make fast` build the two images.

First lesson of the section. Next: [02-multi-stage-builds](../02-multi-stage-builds/). Section index: [docker/](../). Related: [stateless services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) (an image that bakes in nothing but code and dependencies is what makes a service stateless and cheap to rebuild).

![The build context feeds two Dockerfiles; in the slow one COPY . . invalidates pip install on every code change, in the fast one requirements.txt is copied first so only the COPY of the code is rebuilt](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  subgraph slow[Dockerfile.slow]
    S1["ARG VERSION (early)"] --> S2["COPY . ."] --> S3["RUN pip install"]
  end
  subgraph fast[Dockerfile.fast]
    F1["COPY requirements.txt"] --> F2["RUN pip install"] --> F3["COPY orders/"] --> F4["ARG VERSION (late)"]
  end
  code[orders/*.py changed] -->|busts| S2
  code -->|busts only| F3
```

## The problem

An image is a stack of layers, and BuildKit reuses a layer only if the instruction **and everything it depends on** are unchanged. `COPY` is keyed by the checksum of the files it copies; `RUN` by its command line, its environment (including every `ARG` in scope) and the layer below it. The first miss invalidates every later step.

Put `COPY . .` before `pip install` and a one-line change in `orders/app.py` reinstalls 14 packages. Measured on the Python orders service with a warm cache:

| Change | `Dockerfile.slow` | `Dockerfile.fast` |
|---|---|---|
| none | all steps `CACHED` | all steps `CACHED` |
| one line in `orders/app.py` | `COPY . .` and `pip install` re-run, **7.0 s** | only `COPY orders/` re-runs, **0.33 s** |
| `--build-arg VERSION=1.2.3` | `pip install` re-runs (the ARG is in its environment) | nothing above the `ARG` re-runs |
| a file under `tests/` | nothing (`.dockerignore`) | nothing |

Seven seconds is small here. With a 400 MB `node_modules`, a Maven download or a CUDA wheel it is ten minutes per CI run, multiplied by every push of every developer, and each run uploads a new copy of the dependency layer to the registry.

## When to use it and when not to

**Always** order the steps from least to most often changed: base image, OS packages, dependency manifests, dependency install, code, build metadata. It costs nothing.

**Copy only what the step needs** (`COPY requirements.txt .`, not `COPY . .`) when the step is expensive. For cheap steps the readability of one `COPY` can win.

**Do not** rely on the layer cache in CI alone: a fresh runner has an empty cache. Lesson [07](../07-buildkit-cache-and-secrets/) adds cache mounts, and CI usually exports the cache to the registry (`--cache-to type=registry`) or to the GitHub Actions cache.

## Requirements

**Functional**

- `Dockerfile.fast` copies `requirements.txt`, installs, then copies `orders/`; it never copies the whole context; `ARG VERSION` comes after the install.
- `Dockerfile.slow` is the counterexample: `COPY . .` first and `ARG VERSION` before `pip install`.
- Both images serve the orders contract (same entrypoint, exec form, non-root user).

**Non-functional**

- After a code change, the fast build re-runs exactly one step (`COPY orders/ ./orders/`); the slow build re-runs the install.
- A new version number busts the slow build and nothing in the fast build.
- `apps/orders/python/.dockerignore` keeps `tests/`, caches and `README.md` out of the context.
- The layers in `docker history` match the plan in the regression golden: only `COPY`, `ADD`, `RUN` and `WORKDIR` add bytes.

## How it works

The fast Dockerfile ([Dockerfile.fast](Dockerfile.fast)) puts the expensive step behind the smallest possible input:

```dockerfile
COPY requirements.txt .
RUN pip install -r requirements.txt
# 2. The code: changes on every commit, so it comes after the expensive step.
COPY orders/ ./orders/
# 3. Build metadata last: a new version number invalidates nothing above.
ARG VERSION=dev
ENV APP_VERSION=${VERSION}
```

The slow one ([Dockerfile.slow](Dockerfile.slow)) makes two classic mistakes:

```dockerfile
ARG VERSION=dev
ENV APP_VERSION=${VERSION} ...
COPY . .
RUN pip install -r requirements.txt
```

`ARG VERSION` is in scope for the `RUN`, so a release build with a new version re-runs `pip install` even when nothing else changed. `COPY . .` hashes every file in the context, so any edit busts it (a `.pyc` would too, if `.dockerignore` did not leave it out).

The context is what the client sends to BuildKit. [apps/orders/python/.dockerignore](../../apps/orders/python/.dockerignore) leaves out `tests`, `__pycache__`, `.pytest_cache`, `.venv`, `requirements-test.txt`, `pytest.ini`, `README.md` and the Dockerfiles, so editing a test does not even reach the builder.

`PIP_NO_CACHE_DIR=1` keeps pip's download cache out of the layer; lesson 07 gets the speed back with a cache mount instead.

## Run it

```bash
make fast slow       # build both images
make history         # docker history of each: one row per instruction, with sizes
make unit            # the ordering rules, offline
make regression      # the layer plan of both Dockerfiles against golden/layer_plan.json
make integration     # rebuild after a code change, a version change and a tests/ change; read the cache hits
```

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_layer_order.py](tests/unit/test_layer_order.py) | fast: requirements before install before code, `ARG VERSION` after the install, no `COPY . .`; slow is the counterexample; both pin the base and use exec form; `.dockerignore` covers tests and caches |
| regression | [tests/regression/test_layer_plan.py](tests/regression/test_layer_plan.py) | every instruction of both Dockerfiles, which ones write a layer and which variables are in scope, against `golden/layer_plan.json` |
| integration | [tests/integration/test_layer_cache_rebuild.py](tests/integration/test_layer_cache_rebuild.py) | on a copy of the app: a code change re-runs only `COPY orders/` in the fast build and the install in the slow one; a new `VERSION` busts only the slow build; a `tests/` change busts nothing; `docker history` matches the plan |

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| Every CI build reinstalls dependencies | slow build: `pip install` not `CACHED` after a code change | copy the manifest first, the code after |
| Release builds are slow, dev builds fast | `--build-arg VERSION` busts the slow build's install | declare `ARG` right before the step that uses it |
| Editing docs or tests triggers a full rebuild | without `.dockerignore`, `COPY . .` would see them | keep the context minimal; review `.dockerignore` with the Dockerfile |
| A secret file in the repo ends up in the image | `COPY . .` copies everything not ignored | ignore it, and pass secrets as build secrets (lesson 07) |
| "It used the old code" | a `RUN git clone` or `RUN curl` is cached by its command line, not by what it downloads | pin what it fetches (commit, checksum) or `ADD --checksum` |

## Real-world notes

- Teams usually enforce the order with a linter (hadolint) and code review; this lesson's unit test is the same idea written for one Dockerfile.
- The CI cache is the bigger lever: `docker buildx build --cache-from type=registry,ref=... --cache-to type=registry,ref=...,mode=max` lets a fresh runner reuse layers from the last build. `mode=max` also exports intermediate stages, which matters with multi-stage builds.
- Lock files beat ranges: a `requirements.txt` with exact pins (as here) gives the same layer every time; `fastapi>=0.100` gives a different one whenever upstream releases.
- Layer order also affects pulls: nodes pull only the layers they do not have, so a dependency layer that rarely changes is downloaded once per node, and a deploy moves only the small code layer.
