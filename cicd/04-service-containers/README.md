# Service containers: the orders service tested against a real PostgreSQL, in CI and on your laptop

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-04-service-containers.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> GitHub Actions service containers, postgres:17.12, golang:1.27.5-bookworm, Go 1.27, Docker. From this folder: `make test`; `make db-up smoke db-down` runs the workflow's database and smoke test on your machine.

Builds on [02-matrix-and-caching](../02-matrix-and-caching/) (a conditional PostgreSQL service per matrix job). Next: [05-build-scan-push](../05-build-scan-push/). Section index: [cicd/](../). Related: [connection pooling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/connection-pooling) (what the orders service's pgx pool does against this database) and [PostgreSQL](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/postgresql).

![The runner creates a network and starts postgres:17.12 with the job's env and a pg_isready health check; once healthy, the on-runner job reaches it on localhost:5432 through a published port and the in-container job reaches it by its alias postgres:5432; both run db-smoke.sh, which checks the store, a restart and the row count](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  N[docker network create] --> P[(postgres:17.12<br/>alias postgres<br/>health: pg_isready)]
  P -->|localhost:5432<br/>published port| R[job on-runner<br/>steps on the VM]
  P -->|postgres:5432<br/>network alias| C[job in-container<br/>golang:1.27.5-bookworm]
  R --> S[db-smoke.sh]
  C --> S
```

The example workflow is [workflows/integration-db.yml](workflows/integration-db.yml); it never runs on this repository. [scripts/services_to_docker.py](scripts/services_to_docker.py) prints the docker commands its `services:` block turns into.

## The problem

Unit tests against an in-memory store prove the HTTP contract, not the SQL. A `CREATE TABLE` that only works on an empty database, a column type that PostgreSQL rejects, or a pool that never reconnects pass every in-memory test and fail on the first deploy. Mocking the driver tests your mock.

A shared test database in the cloud is slow to reach (tens of milliseconds per query instead of under one), shared between parallel runs (one run's `TRUNCATE` breaks another), and needs a secret in CI. A service container is a fresh database per job, on the same host, gone when the job ends. The usual trap is timing: the PostgreSQL process accepts TCP before it accepts queries; a job that starts tests when the port opens fails intermittently.

## When to use it and when not to

Use service containers for dependencies that run as a single container and start in seconds: PostgreSQL, MySQL, Redis, a message broker, an S3 emulator. Use the same image tag as production.

**Do not** use them for things that need a cluster (a Kafka with three brokers and a schema registry, a Kubernetes API): use kind or Docker Compose in a step instead. They run only on Linux runners. Do not reuse a service across jobs: each job gets its own, which is the point.

## Requirements

**Functional**

- Each job starts `postgres:17.12` with the user, password and database that its `DATABASE_URL` uses.
- The runner waits for `pg_isready -h 127.0.0.1 -U orders -d orders` to pass (every 5 s, up to 10 tries) before the first step.
- `on-runner` publishes `5432:5432` and connects to `localhost`; `in-container` publishes nothing and connects to `postgres`, the service's network alias.
- `db-smoke.sh` checks that `/version` reports `postgres`, creates an order, restarts the service, reads the order back, and (when `PG_CONTAINER` is set) counts the rows with `psql` inside the service container.

**Non-functional**

- Images pinned by exact tag; read-only token; timeouts; the password is a throwaway test value, not a secret.
- The integration test runs the same image, env and health options as the workflow, taken from the workflow file, not copied.

## How it works

**The service** (`integration-db.yml`):

```yaml
services:
  postgres:
    image: postgres:17.12
    env:
      POSTGRES_USER: orders
      POSTGRES_PASSWORD: orders-test-only
      POSTGRES_DB: orders
    ports:
      - 5432:5432
    options: >-
      --health-cmd "pg_isready -h 127.0.0.1 -U orders -d orders"
      --health-interval 5s
      --health-timeout 5s
      --health-retries 10
```

`options` is appended to the runner's `docker create` command as is; a Docker health check is the only signal the runner waits for. Without one, steps start as soon as the container is created.

**Why `-h 127.0.0.1`.** On its first start the PostgreSQL image creates the user and the database on a temporary server that listens only on the Unix socket, stops it, and starts the real one. `pg_isready` without `-h` uses that socket, so it can pass during the setup, and the first connection over the network is then refused. The integration test makes the setup take 8 seconds: without `-h` Docker reports `healthy` in the middle of it.

**Reaching it.** Steps on the VM are outside the job's Docker network, so they need a published port and `localhost`. Steps in a job container are on the network, so they use the service id as host name and the container port; no publishing needed, and no port clashes between parallel jobs on one machine.

**Context.** `${{ job.services.postgres.id }}` is the service's container id; the workflow passes it as `PG_CONTAINER` so the smoke script can run `docker exec <id> psql ... 'SELECT count(*) FROM orders'`.

**Running it locally.** `services_to_docker.py` turns the block into:

```
docker network create gha-net
docker run --detach --name gha-postgres --network gha-net --network-alias postgres --env POSTGRES_USER=orders ... --publish 5432:5432 --health-cmd 'pg_isready -h 127.0.0.1 -U orders -d orders' --health-interval 5s --health-timeout 5s --health-retries 10 postgres:17.12
```

The integration test runs these commands (with a free host port), waits for `docker inspect` to report `healthy`, builds the orders binary and runs `db-smoke.sh`: once on this machine against `localhost`, once inside a `golang:1.27.5-bookworm` container on the network against `postgres:5432`.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make lint` | actionlint and the repository rules |
| `make commands` | the docker commands for both jobs |
| `make db-up`, `make smoke`, `make db-down` | start the on-runner job's PostgreSQL on port 5432, run the smoke script, clean up |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c04_services.py` | actionlint and the rules (container and service images pinned); each job's `DATABASE_URL` matches the service's user, password, database, host and port; the health check is `pg_isready` with 10 retries; only `on-runner` publishes a port; the docker translation (alias, env, ports, options, host-port override, empty image skipped, random host port); shellcheck on `db-smoke.sh` |
| regression | `tests/regression/test_c04_commands.py` | the docker commands and the address each job's steps use equal `golden/docker-commands.json` |
| integration | `tests/integration/test_c04_postgres_service.py` | with Docker: the service becomes healthy, and only when it answers over the network, also with a slow first start; the orders binary on this machine uses PostgreSQL, keeps an order across a restart, and `psql` in the service container counts 1 row; the same from a `golang:1.27.5-bookworm` container on the job network via `postgres:5432`; without `DATABASE_URL` the script says what is missing |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| No health check | `connection refused` or `the database system is starting up` in the first test, intermittently | `--health-cmd pg_isready` in `options` |
| `pg_isready` without `-h` | `healthy` during the image's first-start setup, then `connection refused`, more often on a slow runner | `pg_isready -h 127.0.0.1` |
| `localhost` from a job container | `connection refused`: localhost is the job container itself | use the service id (`postgres`) as host |
| Service id as host from a VM job | `no such host` | publish the port and use `localhost` |
| `ports: [5432]` without a host port | the service gets a random host port | `${{ job.services.postgres.ports[5432] }}`, or `5432:5432` |
| `postgres:latest` | a new major version changes defaults (auth method, collation) mid-week | pin the tag the production database runs |
| Service on macOS or Windows | `Container operations are only supported on Linux runners` | Linux runners for integration jobs |
| `go build` in a container on a checkout owned by another user | `error obtaining VCS status` | `-buildvcs=false`, or `git config --global --add safe.directory` |

## Real-world notes

- Teams run integration tests against the exact production image and version, and also run their migrations first, so the schema under test is the one that ships.
- When tests need several dependencies that talk to each other, Docker Compose in a step (`docker compose up --wait`) is easier to reproduce locally than several service containers; Testcontainers does the same from inside the test code.
- A service per job costs 5 to 15 seconds of start-up; for large suites people start one service per job and isolate tests with a schema or transaction per test rather than a container per test.
