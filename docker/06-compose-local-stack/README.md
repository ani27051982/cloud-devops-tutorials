# Compose local stack: orders and PostgreSQL 17 with one command, started in the right order, data kept across restarts

Author: Animesh Kumar Dubey

> Docker Compose v2 (tested with v5.8), `postgres:17.12`, the Go orders image from [apps/orders/go](../../apps/orders/go/) and the Java and Python images of lesson 02. From this folder: `make test`; `make up` starts the stack on 127.0.0.1:8080, `make down` stops it and keeps the data.

Builds on [05-healthchecks](../05-healthchecks/) (Compose waits on health states). Next: [07-buildkit-cache-and-secrets](../07-buildkit-cache-and-secrets/). Section index: [docker/](../). Related: [PostgreSQL](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/postgresql) (the database the stack runs) and [connection pooling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/connection-pooling). The same pair runs on Kubernetes in [kubernetes/07-statefulset-postgres](../../kubernetes/07-statefulset-postgres/) and as CI service containers in [cicd/04-service-containers](../../cicd/04-service-containers/).

![Two env files configure the stack: local.env is interpolated into compose.yaml, orders.env is passed into the orders containers; db (postgres 17.12, named volume, pg_isready healthcheck) must be healthy before orders starts; the tools and polyglot profiles add psql and the Java and Python services](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  L[env/local.env] -.->|"${DB_USER} ${DB_PASSWORD}"| C[compose.yaml]
  C --> DB[("db<br/>postgres:17.12<br/>volume pgdata")]
  DB -->|service_healthy| O["orders (Go)<br/>127.0.0.1:8080"]
  E[env/orders.env] -.->|env_file| O
  DB -->|service_healthy| P["psql<br/>profile tools"]
  E -.-> J["orders-java :8081<br/>profile polyglot"]
  E -.-> Y["orders-python :8082<br/>profile polyglot"]
```

## The problem

Running the service locally by hand means four `docker run` commands with a network, a volume, eleven flags and a password typed on the command line, in the right order. Teams write that once in a wiki and it drifts. The common shortcuts each fail in a specific way:

| Shortcut | What happens |
|---|---|
| `depends_on: [db]` (started, not healthy) | orders starts while PostgreSQL is still running `initdb`; its first queries fail and `/healthz/ready` says `DB_DOWN` until the app retries |
| no named volume | `docker compose down` deletes every order; each morning starts from an empty database |
| `ports: ["8080:8080"]` | the service, and a database published the same way with its password from the wiki, are reachable from the whole café Wi-Fi |
| passwords in `compose.yaml` | they end up in git and in every fork |
| default `stop_grace_period` (10 s) | shorter than drain (2 s) + grace (10 s): Compose kills orders mid-request |

This lesson's stack starts with `docker compose --env-file env/local.env up -d --wait`, returns only when `db` is healthy and `orders` is running (its image has no healthcheck, so readiness is still `/healthz/ready`), and the integration test proves an order survives `restart` and `down`/`up`.

## When to use it and when not to

**Use Compose** for a developer's local stack, for integration tests in CI (as here), and for small single-host deployments.

**Use profiles** for what only some people need (a SQL shell, other language versions, a load generator) so `up` stays fast for everyone else.

**Do not** use it as a production orchestrator for anything that needs more than one host, rolling updates or autoscaling; that is Kubernetes or a managed container service. **Do not** commit real credentials in env files: `env/local.env` holds a local-only password, and real environments inject secrets from a secret store.

## Requirements

**Functional**

- `db` is `postgres:17.12` with a `pg_isready` healthcheck and a named volume `pgdata`.
- `orders` uses PostgreSQL (`/version` reports `store: postgres`), gets its settings from `env/orders.env`, and starts only after `db` is healthy (`condition: service_healthy`, `restart: true`).
- An order created through the API survives `docker compose restart orders` and `docker compose down` + `up`, and `psql` (profile `tools`) sees it in the table.
- `docker compose stop orders` exits 0 with `shutdown complete` in the logs.
- `--profile polyglot` adds the Java (8081) and Python (8082) versions, which report their language, `store: memory` and the same greeting.

**Non-functional**

- Every port is published on 127.0.0.1 only; third-party images are pinned to exact tags.
- No literal secret in `compose.yaml`; required variables fail fast with `${DB_USER:?...}`.
- `stop_grace_period` (15 s) covers `DRAIN_DELAY_SECONDS` + `SHUTDOWN_GRACE_SECONDS` (2 + 10).
- `orders` runs read-only, with all capabilities dropped and `no-new-privileges`.
- `docker compose config --quiet` accepts the file.

## How it works

The start order comes from the database's healthcheck and the condition on it ([compose.yaml](compose.yaml)):

```yaml
  db:
    healthcheck:
      # $$ is a literal $: the variable is expanded by the shell in the container, not by Compose.
      test: ["CMD-SHELL", "pg_isready -U \"$$POSTGRES_USER\" -d \"$$POSTGRES_DB\""]
      interval: 5s
      start_period: 30s
      start_interval: 1s
  orders:
    depends_on:
      db:
        condition: service_healthy   # not just "started": PostgreSQL accepts connections
        restart: true                # restart orders when db is restarted by Compose
```

The integration test reads the output of `up` and checks that the line `...-db-1 Healthy` comes before `...-orders-1 Starting`.

Two env files with two jobs:

- `--env-file env/local.env` is for **Compose itself**: it fills `${DB_USER}`, `${DB_PASSWORD}`, `${DB_NAME}` and `${ORDERS_PORT}` in the YAML. (`.env` would be read automatically, but this repository ignores `.env` files in git, so the file is named and passed explicitly.)
- `env_file: env/orders.env` is for **the container**: `APP_VERSION`, `GREETING`, `DRAIN_DELAY_SECONDS`, `SHUTDOWN_GRACE_SECONDS`.

```yaml
    environment:
      DATABASE_URL: postgres://${DB_USER}:${DB_PASSWORD}@db:5432/${DB_NAME:-orders}?sslmode=disable
    ports:
      - "127.0.0.1:${ORDERS_PORT:-8080}:8080"
    stop_grace_period: 15s
```

`db` resolves through the project network Compose creates; nothing outside the stack can reach PostgreSQL because it publishes no port.

Data lives in the named volume `pgdata` (`cdt-orders_pgdata`), which `down` keeps and `down --volumes` deletes.

The image of every service can be overridden (`ORDERS_IMAGE`, `ORDERS_JAVA_IMAGE`, `ORDERS_PYTHON_IMAGE`), which is how the tests run a freshly built image under a unique project name and port without touching a developer's running stack.

## Run it

```bash
make up              # build orders, start db, wait for healthy, start orders
curl -s -XPOST localhost:8080/orders -d '{"item":"book","quantity":2}'
make psql            # psql inside the network:  table orders;
make polyglot        # + Java on 8081 and Python on 8082
make ps logs
make down            # stops everything and keeps the volume
docker compose --env-file env/local.env --profile tools --profile polyglot down --volumes   # also deletes the data
make unit regression integration
```

The whole integration run (build, `up --wait`, restart, down/up, psql, graceful stop, polyglot profile) takes about 22 s with images cached.

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | [tests/unit/test_compose_rules.py](tests/unit/test_compose_rules.py) | `service_healthy` dependency and a db healthcheck; named volume; exact image tags; localhost-only ports; optional services in profiles; no literal secrets and `:?` on required ones; `stop_grace_period` covers drain + grace; env files define every variable used; `docker compose config --quiet` passes; `make down` keeps the volume |
| regression | [tests/regression/test_compose_summary.py](tests/regression/test_compose_summary.py) | services, images, build contexts, start conditions, ports, profiles, env keys and the database URL (password masked), computed from the YAML without Docker, against `golden/compose_summary.json` |
| integration | [tests/integration/test_compose_stack.py](tests/integration/test_compose_stack.py) | db `Healthy` before orders `Starting`; an order survives restart and down/up and is in PostgreSQL; `compose stop` exits 0 after the drain; the polyglot profile serves Java and Python with the shared settings |

## Failure modes

| What breaks | How the lesson shows it | Fix |
|---|---|---|
| App fails its first queries at start-up | without `service_healthy`, orders starts while PostgreSQL initialises | healthcheck on the dependency + `condition: service_healthy` |
| Data gone after `down` | anonymous or no volume | named volume; `down --volumes` only on purpose |
| `required variable DB_USER is missing a value` | `up` without `--env-file env/local.env` | pass the env file (the Makefile does) |
| Database exposed on the network | `ports: ["5432:5432"]` | no published port for the database; `127.0.0.1:` for the app |
| Requests cut on every `docker compose down` | grace period shorter than drain + in-flight time | `stop_grace_period` above `DRAIN_DELAY_SECONDS` + `SHUTDOWN_GRACE_SECONDS` |
| Two stacks fight over ports and volumes | same project name | `-p <name>` per stack (the tests use a random one) |

## Real-world notes

- Most teams keep a `compose.yaml` for local development even when production is Kubernetes; the trick is to keep the app's configuration in environment variables so both read the same contract.
- `docker compose up --wait` makes Compose usable in CI: the job fails if a service with a healthcheck never becomes healthy, instead of failing later with a confusing connection error. A service without one counts as up as soon as it runs.
- `develop.watch` (Compose's file sync) and bind mounts make the inner loop faster; this lesson rebuilds the image instead, so what runs locally is exactly what CI builds.
- For more than a handful of services, teams split files (`compose.yaml` plus `compose.override.yaml` or `include:`) and use profiles per team, so nobody starts forty containers to work on one.
