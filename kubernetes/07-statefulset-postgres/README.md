# StatefulSet PostgreSQL: a stable identity, a volume per pod, and data that survives the pod

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0) with its default `standard` StorageClass (local-path provisioner), `postgres:17.12-alpine`, kustomize v5.8.3, the shared `orders:dev` image with `DATABASE_URL`. Run `make test` from inside this folder.

Builds on [01-deployments-and-services](../01-deployments-and-services/) (whose in-memory orders lived and died with each pod) and [02-configmaps-and-secrets](../02-configmaps-and-secrets/) (generated Secrets). [11](../11-rbac-and-service-accounts/) limits who may read the credentials. Related in engineering-tutorials: [replication-read-replicas](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/replication-read-replicas), [connection-pooling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/connection-pooling) and the [postgresql](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/postgresql) lessons.

![The client calls orders through its Service; orders connects to postgres-0.postgres through a headless Service; the StatefulSet pod mounts PVC data-postgres-0, bound to a local-path PV](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  C[port-forward svc/orders] --> S[Service orders] --> O[orders x2<br/>DATABASE_URL]
  O -->|postgres-0.postgres:5432| H[headless Service<br/>clusterIP None]
  H --> P[StatefulSet postgres<br/>pod postgres-0]
  P -->|mounts| V[PVC data-postgres-0<br/>1Gi RWO, Retain]
  V --> PV[PV local-path<br/>StorageClass standard]
  P -.->|deleted| P2[new postgres-0<br/>same name, same PVC]
  P2 --> V
```

## The problem

A Deployment treats pods as cattle: random names (`orders-7f9c-x2kq`), any node, no disk of their own. That is right for the orders service and wrong for its database. Run PostgreSQL in a Deployment with an `emptyDir` and every pod restart (node drain, OOM, image update) starts from an empty data directory: in [01](../01-deployments-and-services/) the in-memory store already showed the effect, where a second request could land on a pod that never saw the order. Give the Deployment a single PVC and two replicas, and on a rollout the new pod waits for a `ReadWriteOnce` volume the old pod still holds (`Multi-Attach error`), or both write to the same data directory and corrupt it. A database needs three things a Deployment does not give: a **stable name** clients can find (`postgres-0`), a **volume that follows that name** across rescheduling, and **ordered** start and stop. That is a StatefulSet.

## When to use it and when not to

**Use a StatefulSet when**

- each replica owns data or an identity: databases, Kafka, ZooKeeper, Elasticsearch, etcd;
- clients or peers address a specific replica (`postgres-0` is the primary, `kafka-2` owns some partitions);
- start-up order matters (replica 1 joins after replica 0 is ready).

**Do not use one (or not alone) when**

- the workload is stateless: a Deployment rolls faster and schedules anywhere;
- you need high availability for a production database: one StatefulSet pod is a single point of failure. Use an operator (CloudNativePG, Crunchy PGO, Zalando) that adds replication, failover and backups, or a managed database;
- the data must outlive the node with local-path storage: local volumes are tied to one node; production uses network block storage (EBS, PD, Azure Disk) through a CSI driver.

## Requirements

**Functional**

- StatefulSet `postgres`, 1 replica, governed by headless Service `postgres` (`clusterIP: None`), so pod `postgres-0` resolves as `postgres-0.postgres`;
- `volumeClaimTemplates`: `data`, 1Gi, `ReadWriteOnce`, StorageClass `standard`; `PGDATA` in a sub-directory of the volume;
- `persistentVolumeClaimRetentionPolicy`: `Retain` when deleted and when scaled down;
- `pg_isready` startup, readiness and liveness probes; non-root (uid 70), read-only root filesystem with `emptyDir` for the socket directory and `/tmp`;
- orders gets `DATABASE_URL=postgres://orders:$(POSTGRES_PASSWORD)@postgres-0.postgres:5432/orders?sslmode=disable` with the password from the generated Secret.

**Non-functional (measured on kind)**

- an order created through the Service is readable after `kubectl delete pod postgres-0`;
- the new `postgres-0` mounts the same PVC bound to the same PV, with restart count 0 (a new pod, not a restarted container);
- orders reports `store: postgres` and is back to 2 ready replicas within 3 minutes.

## How it works

| File | What it is |
|---|---|
| [`k8s/postgres-service.yaml`](k8s/postgres-service.yaml) | headless governing Service |
| [`k8s/postgres-statefulset.yaml`](k8s/postgres-statefulset.yaml) | the StatefulSet and its claim template |
| [`k8s/orders-deployment.yaml`](k8s/orders-deployment.yaml), [`k8s/orders-service.yaml`](k8s/orders-service.yaml) | orders using the database |
| [`k8s/kustomization.yaml`](k8s/kustomization.yaml) | the generated credentials Secret (demo only) |

Identity and storage:

```yaml
spec:
  serviceName: postgres
  persistentVolumeClaimRetentionPolicy: {whenDeleted: Retain, whenScaled: Retain}
  volumeClaimTemplates:
    - metadata: {name: data}
      spec:
        accessModes: ["ReadWriteOnce"]
        storageClassName: standard
        resources: {requests: {storage: 1Gi}}
```

For ordinal 0 the controller creates PVC `data-postgres-0` (template name, set name, ordinal) once, and never deletes it unless the retention policy says so. Delete the pod and the controller creates a new `postgres-0` that claims the same PVC; kind's local-path provisioner created the PV on one node, so the pod is scheduled back to that node (`WaitForFirstConsumer` binding plus node affinity on the PV). The headless Service gives each pod an A record `postgres-0.postgres.<namespace>.svc.cluster.local` instead of one virtual IP for all of them.

Credentials without putting the password in the manifest:

```yaml
          env:
            - name: POSTGRES_PASSWORD
              valueFrom:
                secretKeyRef: {name: postgres-credentials, key: POSTGRES_PASSWORD}
            - name: DATABASE_URL
              value: postgres://orders:$(POSTGRES_PASSWORD)@postgres-0.postgres:5432/orders?sslmode=disable
```

`$(VAR)` is expanded by the kubelet from variables defined **earlier** in the same list (the unit test checks the order). kustomize rewrites `postgres-credentials` to its hash-suffixed name in both the StatefulSet's `envFrom` and the orders `secretKeyRef`.

Start-up and failure handling: the orders service retries the database for 60 s before it starts listening, so its `startupProbe` allows 90 s; its readiness answers `503 DB_DOWN` while PostgreSQL is away, which takes it out of the Service after three failed probes, up to 9 s here. Until then requests get a `500`; after that both replicas are out, because they share the database, and clients get a refused connection. Readiness cannot hide a lost shared database, it only stops sending traffic to pods that cannot answer. The PostgreSQL probes all run `pg_isready` against 127.0.0.1; the startup probe allows 120 s for the first `initdb`.

Running PostgreSQL as uid 70 with a read-only root filesystem works because everything it writes lives in mounted volumes: `PGDATA` on the PVC, the Unix socket in an `emptyDir` at `/var/run/postgresql`, temporary files in an `emptyDir` at `/tmp`.

## Run it

```bash
make deploy        # namespace orders-07
make order         # POST an order through a port-forward
make kill-db       # delete postgres-0 and wait for the new one
make orders        # GET /orders: the order is still there
make psql          # psql inside postgres-0
make test
make clean         # deletes the namespace, the PVC and (local-path) the data
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_statefulset_static.py`](tests/unit/test_statefulset_static.py) | kubeconform strict; headless Service governs the set; one retained 1Gi RWO claim on `standard`, `PGDATA` inside it; pinned `postgres:17.x-alpine` with `pg_isready` probes; `DATABASE_URL` built from the Secret in the right order, password not in the manifest; both non-root with read-only roots |
| regression | [`tests/regression/test_statefulset_render.py`](tests/regression/test_statefulset_render.py) | the render equals [`golden/k8s.yaml`](tests/regression/golden/k8s.yaml) |
| integration | [`tests/integration/test_statefulset_cluster.py`](tests/integration/test_statefulset_cluster.py) | on kind: PVC bound, `store: postgres`, an order created; `postgres-0` deleted and re-created with a new UID, same PV, restart count 0; orders back to 2 ready; the order reads back unchanged |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| Database in a Deployment with `emptyDir` | data gone after every restart | StatefulSet with `volumeClaimTemplates` |
| Two pods, one RWO volume | `Multi-Attach error for volume`, rollout stuck | one claim per pod (StatefulSet) |
| `PGDATA` at the volume root | `initdb: directory ... exists but is not empty` (lost+found on ext4) | a sub-directory |
| Node with the local volume is gone | pod Pending forever (`volume node affinity conflict`) | network storage via CSI; for local storage, restore from backup |
| PVC deleted with the StatefulSet | data lost on `kubectl delete sts` with `whenDeleted: Delete` | `Retain` (here) and backups |
| Clients use the headless name before the pod is ready | `could not resolve host`: a headless Service publishes the name only while the pod is ready (unless `publishNotReadyAddresses` is set) | readiness on the database, app-side retries (orders retries 60 s) |
| Credentials in Git | they are in the history forever | External Secrets or Sealed Secrets; rotate |
| Changing `volumeClaimTemplates` | `spec: Forbidden: updates to statefulset spec for fields other than ...` | resize PVCs directly (if the StorageClass allows expansion) or migrate |

## Real-world notes

- Most teams run production PostgreSQL either managed (RDS, Cloud SQL, Azure Database) or with an operator; a hand-written StatefulSet like this one is the right way to understand what the operator manages: streaming replicas as more ordinals, a switchover that relabels the primary, WAL archiving and point-in-time recovery to object storage.
- `podManagementPolicy: Parallel` speeds up start of peers that do not depend on each other (Cassandra, Elasticsearch data nodes); keep `OrderedReady` where joining needs a running predecessor.
- Volume expansion: if the StorageClass has `allowVolumeExpansion: true`, edit each PVC's request; the template cannot be changed in place, so operators re-create the StatefulSet with `--cascade=orphan`.
- Connection counts matter more than CPU: each orders pod opens up to 10 connections (`SetMaxOpenConns(10)`); 50 pods would exceed PostgreSQL's default `max_connections` of 100. PgBouncer in front is standard practice.
- Backups are not optional because "the PVC is retained": a retained volume protects against deleting the StatefulSet, not against a bad migration or a lost disk.
