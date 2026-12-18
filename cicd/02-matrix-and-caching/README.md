# Matrix and caching: six jobs from one definition, and a Go cache keyed so it stays correct

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-02-matrix-and-caching.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> GitHub Actions (`ubuntu-24.04`, `ubuntu-24.04-arm`, `macos-15`), actions/cache@v4, actions/setup-go@v5, Go 1.27, postgres:17.12, Python 3.13. From this folder: `make test`; `make expand` prints the jobs the matrix starts.

Builds on [01-actions-anatomy](../01-actions-anatomy/) (expressions and job graphs; its expression evaluator is reused here). Next: [03-reusable-workflows-and-composite-actions](../03-reusable-workflows-and-composite-actions/). Section index: [cicd/](../). Related: [vertical vs horizontal scaling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/vertical-vs-horizontal) (a matrix is horizontal scaling of a test run) and [multi-level caching](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/caching-layers/multi-level-cache) (exact key, then a fallback prefix).

![The matrix os x go x store gives six combinations; exclude drops macos with postgres; include adds race to one job and adds a new go stable job; the six jobs run on three runner types and save four caches keyed by OS, architecture, Go version and the go.sum hash, with a restore-key prefix as fallback](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  A[os x go x store<br/>6 combinations] --> X[exclude<br/>macos-15 + postgres]
  X --> I[include<br/>race on one job, go stable as a new job]
  I --> J[6 jobs, max-parallel 4]
  J -->|key| C[(go-OS-ARCH-GO-hash go.sum)]
  C -.miss.-> R[(restore-keys<br/>go-OS-ARCH-GO-)]
```

The example workflow is [workflows/test-matrix.yml](workflows/test-matrix.yml); it never runs on this repository.

## The problem

Without a matrix you copy the test job once per platform and the copies drift. With one, the rules for `include` and `exclude` are not obvious: an `include` entry that does not fit any combination silently becomes a new job, and one that names only new keys is added to every job. Mistakes show up as 40 jobs where you expected 8, or as a "Linux arm64" job that never runs.

Without a cache, every job downloads modules and compiles from scratch: in this lesson's integration test the first `go test ./...` with an empty `GOCACHE` takes several seconds and every later run with the same cache reports `(cached)` for every package. A wrong key is worse than none: a key without the Go version restores 1.27 build output into a `stable` job, and a key without `go.sum` keeps serving old modules forever.

## When to use it and when not to

Use a matrix for real differences in where the code runs (OS, CPU architecture, language version, backing store). Use `fail-fast: false` when the combinations tell you different things; keep the default (`true`) for a large matrix where one failure means the change is wrong.

**Do not** build a matrix over things that do not change the result (three Ubuntu versions for a static Go binary): each job costs runner minutes, and macOS minutes cost several times as much as Linux ones on private repositories. Do not cache what is cheaper to download than to restore (small module sets on fast networks), and do not cache build outputs that are not keyed by everything that changes them.

## Requirements

**Functional**

- The matrix produces exactly six jobs: no macOS job with PostgreSQL; `race: true` only on `ubuntu-24.04` with PostgreSQL; one experimental `go: stable` job that may fail without failing the run.
- PostgreSQL jobs start a `postgres:17.12` service with a health check and set `DATABASE_URL`; memory jobs start no service and leave it empty.
- Each job runs `go test` and then smoke-tests the built binary, which must report the store the job asked for.
- The cache key contains the runner OS, the architecture, the Go version and the hash of `go.sum`; the restore key is the same without the hash.

**Non-functional**

- `fail-fast: false`, `max-parallel: 4`, a timeout, read-only token, pinned actions and images.
- `matrix_expand.py` reproduces GitHub's documented `include` example exactly.

## How it works

**Expansion** (`scripts/matrix_expand.py`). Cross product, then `exclude`, then `include`:

```yaml
matrix:
  os: [ubuntu-24.04, ubuntu-24.04-arm, macos-15]
  go: ["1.27"]
  store: [memory, postgres]
  exclude:
    - {os: macos-15, store: postgres}        # 6 -> 5
  include:
    - {os: ubuntu-24.04, store: postgres, race: true}    # added to one existing job
    - {os: ubuntu-24.04, go: stable, store: memory, experimental: true}   # go is a matrix key and "stable" matches nothing: a 6th job
```

An `include` entry is added to every combination whose original values it does not change; values added by earlier entries may be overwritten; an entry that fits nothing becomes a new job. `exclude` entries may name some keys only, and `include` can add back an excluded combination.

**Conditional service.** An empty image means no service container:

```yaml
services:
  postgres:
    image: ${{ matrix.store == 'postgres' && 'postgres:17.12' || '' }}
```

The unit test evaluates this expression for each of the six jobs with lesson 01's evaluator.

**Cache.** `setup-go` has its own cache; it is off here (`cache: false`) so the key is visible:

```yaml
key: go-${{ runner.os }}-${{ runner.arch }}-${{ matrix.go }}-${{ hashFiles('apps/orders/go/go.sum') }}
restore-keys: |
  go-${{ runner.os }}-${{ runner.arch }}-${{ matrix.go }}-
```

On an exact hit the post-job step saves nothing (caches are immutable). On a miss, the newest cache whose key starts with the restore key is restored, and a new cache is saved under the full key at the end. `hashFiles` hashes each file with SHA-256 and then hashes those digests; `matrix_expand.hash_files` does the same so the golden file pins the value.

**Smoke step** (`scripts/smoke.sh`): starts the binary, waits for `/healthz/ready`, checks that `/version` reports the expected store, then creates an order and reads it back.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make lint` | actionlint and the repository rules |
| `make expand` | the six jobs as JSON |
| `make smoke` | build the orders binary and smoke-test the in-memory store |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c02_matrix.py` | actionlint and the rules (including pinned service images); `fail-fast`, `max-parallel`, `continue-on-error`; GitHub's documented `include` example; partial `exclude`; `include` never changes an original value; invalid matrices (empty axis, unknown exclude key, over 256 jobs, an unevaluated `fromJSON`); the six jobs; service image, `DATABASE_URL` and `continue-on-error` per job; cache key parts and restore key; `hashFiles`; exact, partial and missed restores; shellcheck on `smoke.sh` |
| regression | `tests/regression/test_c02_expansion.py` | each job's name, matrix values and cache key equal `golden/expanded-matrix.json`; the `go.sum` hash equals `golden/go-sum-hash.json` (a dependency change shows up here) |
| integration | `tests/integration/test_c02_go_cache.py` | a second `go test` with the same `GOCACHE`, and a run with a copy of it at a new path (a restored cache), report `(cached)`; `smoke.sh` passes with the memory store and fails with `store is memory, expected postgres` when told to expect PostgreSQL |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| `include` entry with a value for an existing key that matches nothing | an extra job appears | expand the matrix in a test and assert the count (`test_the_workflow_matrix`) |
| `fail-fast: true` with an unstable platform | an arm64 flake cancels the amd64 jobs, nothing is learned | `fail-fast: false`, or `continue-on-error` on the unstable combination |
| Cache key without the Go version or architecture | build cache from another toolchain is restored; slow, or wrong objects for cgo | put every input in the key |
| Two jobs with the same key | one saves, the other logs `Unable to reserve cache` | expected (memory and postgres jobs share one cache here); add a key part if they differ |
| `setup-go` cache plus `actions/cache` on the same folders | two restores, then a save conflict | use one (`cache: false` here) |
| Service container on macOS or Windows | `Container operations are only supported on Linux runners` | exclude those combinations, or an empty image |
| 10 GB repository cache limit | old caches are evicted, hit rate drops | fewer, larger keys; delete caches of closed branches |

## Real-world notes

- Large Go and Rust projects cache the module download folder on every job but save build caches only from `main`, so pull requests read but never write, which keeps the 10 GB budget for the default branch.
- A matrix computed by an earlier job (`matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}`) is common in monorepos: the plan job lists the changed services, and the matrix tests only those. `matrix_expand.expand` refuses such a string on purpose; evaluate it first.
- Teams keep an `experimental` axis (next language version, next OS image) with `continue-on-error` so they learn about breakage months before they have to upgrade.
