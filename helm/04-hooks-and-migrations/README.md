# Hooks and migrations: a pre-upgrade Job that migrates PostgreSQL before any new pod starts

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/helm--helm-04-hooks-and-migrations.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/helm.yml)

Author: Animesh Kumar Dubey

> Helm v4.3.2, PostgreSQL 17.12 (`postgres:17.12`), kind v0.33.0, the shared `orders:dev` image (its `DATABASE_URL` mode). From this folder: `make test`; the migration-script test needs only Docker, the release test needs the kind cluster.

Builds on [01-chart-anatomy](../01-chart-anatomy/) (release history) and [02-templates-and-helpers](../02-templates-and-helpers/) (`range`, `required`). Next: [05-dependencies-and-library-charts](../05-dependencies-and-library-charts/). Section index: [helm/](../). Related: [PostgreSQL MVCC](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/postgresql/mvcc) (why DDL in a transaction is safe to roll back) and [SQL schema design](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/sql/schemadesign).

![helm upgrade creates the migrations ConfigMap hook (weight -5), then the Job hook (weight 0) which reads the db-postgres Secret and runs psql against the db StatefulSet; only after the Job succeeded is the v2 Deployment applied, while v1 pods keep serving](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
sequenceDiagram
  participant H as helm upgrade orders
  participant K as Kubernetes
  participant J as Job orders-migrate
  participant P as db-postgres-0
  H->>K: ConfigMap orders-migrations (hook, weight -5)
  H->>K: Job orders-migrate (hook, weight 0)
  K->>J: start pod (postgres:17.12)
  J->>P: pg_isready, then each new *.sql in one transaction
  J-->>K: succeeded (completionTime)
  K-->>H: hook done
  H->>K: Deployment with APP_VERSION v2 (new ReplicaSet)
  Note over K: v2 pods are created after completionTime (asserted)
```

## The problem

The new version of a service needs a new column. If pods start first, their queries fail with `column "note" does not exist` until someone runs the migration. When the readiness probe notices, the rollout stalls and the old pods carry the traffic; when it does not (this service's probe only pings the database), the rollout completes and every pod serves errors. If the migration runs inside the application at startup, every replica races to run it, and a slow `ALTER TABLE` holds up readiness for all of them. A migration that half-applies (the table is created, the next statement fails) leaves a schema no version of the code expects.

A Helm `pre-upgrade` hook runs the migration once, before Helm touches the Deployment, and Helm waits for the Job: if it fails, the upgrade fails and no pod of the new version is created. In the integration test every v2 pod's `creationTimestamp` is at or after the Job's `completionTime`.

## When to use it and when not to

**Use a hook Job** when the chart owns the schema of a database the service uses, migrations are quick (seconds to a few minutes) and additive, and you deploy with Helm.

**Do not** use it for long data backfills (hours): run them as a separate Job or a background worker so the deploy is not blocked for hours, and do not use `pre-install` hooks for a database that the same release creates (hooks run before the release's own objects exist; that is why the database here is a separate release `db`). Argo CD maps both hook types to its own `PreSync` hook, so they run on every sync, and the weights to sync waves; the ordering holds, delete policies follow the sync instead of Helm's events, test it.

## Requirements

**Functional**

- `charts/postgres` (release `db`): PostgreSQL 17.12 in a StatefulSet with a 1Gi volume, a headless Service, and a Secret with `host`, `port`, `username`, `password`, `database` and `url` (password URL-escaped). The password has no default.
- `charts/orders`: the service reads `DATABASE_URL` from that Secret (`database.existingSecret`, required).
- A ConfigMap hook (weight -5) holds `migrate.sh` and every `migrations/*.sql` plus `migrations.extra`; a Job hook (weight 0) runs it on `pre-install` and `pre-upgrade`.
- `migrate.sh` applies each file once, in name order, each together with its `schema_migrations` row in one transaction; a failing file leaves neither its changes nor its row.
- Every migration is additive (no `DROP`, no `RENAME`): old pods keep working while the Job runs and during the rollout.

**Non-functional**

- The Job gives up quickly: `backoffLimit: 1`, `activeDeadlineSeconds: 300` (shorter than Helm's `--timeout 8m` in the tests), `restartPolicy: Never`.
- Non-root containers: the Job and the database run as UID 999, the service as 65532.
- Re-running an upgrade with no new migration applies nothing: `migrations: 0 applied, 3 already present`.

## How it works

**Hook annotations** (`templates/migrate-job.yaml`):

```yaml
annotations:
  helm.sh/hook: pre-install,pre-upgrade
  helm.sh/hook-weight: "0"
  helm.sh/hook-delete-policy: before-hook-creation
```

Helm sorts hooks by weight (then kind, then name), creates them in that order, and waits for each Job to complete before moving on; ConfigMaps are ready once created. Weight `-5` on the ConfigMap guarantees it exists before the Job mounts it. Hook objects are **not part of the release manifest**: an ordinary ConfigMap would not exist yet at pre-install time, which is why the migrations ConfigMap is a hook too.

**Delete policies.** `before-hook-creation` deletes the previous Job right before the next upgrade creates a new one, so the finished Job and its logs (`kubectl logs job/orders-migrate`) stay around for inspection; `hook-succeeded` would delete it immediately (clean, but no evidence); `hook-failed` deletes failed ones (you lose the error). `helm uninstall` does not delete hook objects; deleting the namespace does.

**The script** (`files/migrate.sh`, POSIX `sh`, run by `psql` from the same `postgres:17.12` image):

```sh
psql -v ON_ERROR_STOP=1 -q --single-transaction -f "$file" \
  -c "INSERT INTO schema_migrations (version) VALUES ('$version')"
```

`--single-transaction` wraps the file and the bookkeeping `INSERT` in one `BEGIN ... COMMIT`; PostgreSQL DDL is transactional, so a failure undoes the `CREATE TABLE` too. File names are checked against `[A-Za-z0-9_]` before they are put into SQL.

**Expand, then contract.** Migration 003 (in `examples/values-v2.yaml`) is `ALTER TABLE orders ADD COLUMN IF NOT EXISTS note TEXT NOT NULL DEFAULT ''`. v1 pods insert without naming `note` and keep working. Removing a column is a later, separate release once no running version reads it. A unit test rejects `DROP` and `RENAME` in any migration.

**Why two releases.** `helm install orders` with a database inside the same release would run the pre-install hook before the StatefulSet and the Secret exist: the Job's pod cannot start (`secret "..." not found`), and the install fails when `activeDeadlineSeconds` ends the Job. With a managed database (RDS, Cloud SQL) this question disappears; the `db` release stands in for it here.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make db`, `make install` | database release with a random password, then the service (prints the Job's log) |
| `make upgrade`, `make migrations`, `make jobs` | v2 with migration 003; show `schema_migrations`; list Jobs and pods |
| `make uninstall` | both releases and namespace `h04-demo` |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_h04_hooks.py` | both charts lint and pass kubeconform; ConfigMap and Job are `pre-install,pre-upgrade` hooks, ConfigMap weight below the Job's; Job `backoffLimit 1`, deadline 300 s, `Never`, PG env from the Secret; migrations in order; 001 equals the service's own DDL; no `DROP`/`RENAME`; `DATABASE_URL` from the Secret; missing secret name and password fail with messages; URL escaping of `p@ss w+rd`; `sh -n` on the script |
| regression | `tests/regression/test_h04_golden.py` | orders v1, orders v2 and postgres renders equal the goldens |
| integration (Docker) | `tests/integration/test_h04_migrate_script.py` | against `postgres:17.12`: first run applies 2, second applies 0; a file with `SELECT 1 / 0` fails, its table and row are both absent; fixed, it applies 1 |
| integration (kind) | `tests/integration/test_h04_release.py` | install: Job applied 2, an order is stored in PostgreSQL; upgrade to v2: every new pod created at or after the Job's `completionTime`, column `note` exists, the order survives; a no-op upgrade applies 0; history superseded, superseded, deployed |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| Migration fails | Job `Failed`, `helm upgrade` errors, no new pods; release marked failed | fix the SQL, upgrade again (`before-hook-creation` replaces the Job); old pods were never touched |
| Database in the same release with `pre-install` | the Job's pod stays in `CreateContainerConfigError` (its Secret does not exist yet), the install fails after `activeDeadlineSeconds` | separate release or managed DB (this lesson) |
| Destructive migration (`DROP COLUMN`) before the rollout | old pods error during the rollout window | expand/contract across two releases; unit test blocks `DROP`/`RENAME` |
| Job deadline longer than Helm's `--timeout` | Helm gives up while the Job keeps running; the next upgrade may run two migrations at once | `activeDeadlineSeconds` below `--timeout` |
| `hook-succeeded` delete policy | no logs after a confusing success | `before-hook-creation` (this lesson) |
| Non-transactional statements (`CREATE INDEX CONCURRENTLY`) | `cannot run inside a transaction block` | give such files their own non-transactional path, or plain `CREATE INDEX` for small tables |
| Two pipelines upgrading at once | Helm refuses the second (`another operation (install/upgrade/rollback) is in progress`) | serialise deploys (one fixed CI concurrency group, [cicd/08](../../cicd/08-oidc-to-cloud/)) |

## Real-world notes

- Teams usually run a real migration tool (Flyway, Liquibase, golang-migrate, Atlas) in the hook Job; the shape is identical: a versioned table, one transaction per migration, a lock.
- Large tables need online schema changes (`ADD COLUMN` with a constant default is instant in PostgreSQL 11+; adding an index is not); the hook then only applies the quick parts.
- GitOps tools run the same Job as a `PreSync` hook; some teams prefer a separate pipeline stage so the migration has its own approval and audit trail.
- The hook's database credentials should be a role that can alter the schema, while the service's own role can only read and write rows.
