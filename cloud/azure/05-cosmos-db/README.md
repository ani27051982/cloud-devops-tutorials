# Cosmos DB: choosing the partition key from the workload, budgeting request units, and writing safely with etags and batches

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure--cloud-azure-05-cosmos-db.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)

Author: Animesh Kumar Dubey

> Python 3.13, azure-cosmos 4.17.2, the Cosmos DB Linux emulator `mcr.microsoft.com/cosmosdb/linux/azure-cosmos-emulator:vnext-EN20261123` (NoSQL API over http) in Docker, pytest 9.2.0. No Azure subscription. `make test` from inside this folder (22 unit and regression tests, 11 integration tests; the emulator starts in about 10 seconds).

Builds on [02-blob-storage](../02-blob-storage/) (etags) and [04-service-bus](../04-service-bus/) (the outbox events go there). Equivalents: [aws/05-dynamodb](../../aws/05-dynamodb/), [gcp/05-firestore](../../gcp/05-firestore/). Related in engineering-tutorials: [system-design/databases/sql-vs-nosql](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/sql-vs-nosql), [system-design/databases/cap-consistency-levels](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/cap-consistency-levels) and [system-design/patterns/transactional-outbox](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/transactional-outbox).

![Reads of one order go to the partition key /customerId with the id; a customer's orders are one partition, newest first; orders in a status fan out to every partition with a composite index. Writes are a transactional batch (order plus outbox event), a replace with etag that returns 412 to the second writer, and a server-side patch increment](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  subgraph P["logical partition customerId = c-42"]
    O["order o-1 (_etag)"]
    E["outbox evt-o-1-created"]
  end
  W[place order] -- "execute_item_batch: create order + create event" --> P
  S[status change] -- "replace_item(etag=..., IfNotModified)" --> O
  S -. "412: read again, retry" .-> S
  Pay[payment] -- "patch_item incr /payments" --> O
  R[read] -- "read_item(id, partition_key)" --> O
  D[ops dashboard] -- "cross-partition query, composite (status, createdAt)" --> P
```

## The problem

The orders container was created with the defaults the portal suggests and a partition key chosen in a meeting:

- **`/status` as the partition key.** Four values. 80% of orders are `SHIPPED`, so one logical partition grows to 305 GB after 200 million orders, 15 times the 20 GB a logical partition may hold. And every order is born `NEW`: at 2,000 orders per second that is 20,000 RU/s on a partition that can serve 10,000. A status change is not even an update, because the partition key of an item cannot change: it is a delete in one partition and a create in another. Writes are throttled (429) while the container still has unused throughput.
- **`/createdDay`** spreads storage nicely and sends *every* new order to today's partition: 20,000 RU/s on one value on a sale day.
- **Lost updates.** Two workers read an order, one sets `PAID`, the other `CANCELLED`, the last write wins.
- **Order without its event.** The order was written, the process died before the outbox event, and billing never heard of it.
- **Index everything.** Each order's `lines` array was indexed on every write and never queried: more RUs per write for nothing. And an `ORDER BY status, createdAt` query failed in production for lack of a composite index.

## When to use it and when not to

**Use it when**

- Access is mostly by key and by one partition (a customer, a tenant, a device), at any scale, with single-digit millisecond reads.
- You need multi-region writes or reads with tunable consistency (strong to eventual).
- The schema varies between items, and the query language should still be SQL-like.

**Do not use it when**

- Queries are ad hoc and relational (joins across entities, reporting): Azure SQL or PostgreSQL, or mirroring to Microsoft Fabric for analytics on a copy (it replaces Synapse Link, which takes no new projects).
- The workload is small and steady: provisioned throughput has a 400 RU/s floor (about $23 a month per container); serverless or a relational database may cost less.
- Transactions span partitions: batches are limited to one logical partition and 100 operations.

## Requirements

**Functional**

- Place an order: the order and its `order.created` outbox event in one transactional batch; a repeated id fails the whole batch.
- Read one order by id and customer; list a customer's orders newest first (one partition); list orders in a status newest first (cross-partition).
- Status changes are replace-if-unchanged (etag); concurrent writers with retries make exactly one transition.
- Payment counts are incremented on the server (`patch`), without reads.

**Non-functional (`container.json`, `cosmos_lesson/checks.py`, `cosmos_lesson/partitioning.py`)**

- Partition key `/customerId`, version 2: no logical partition over 20 GB, no partition over 10,000 RU/s at peak, at least 90% of reads naming one partition.
- Consistent indexing; `/lines/*` and `_etag` excluded; a composite index for every two-property `ORDER BY` in `queries`.
- Items under 2 MB; short-lived records in a container with a default TTL.

## How it works

**Choosing the key from data** (`cosmos_lesson/partitioning.py`). A seeded synthetic workload (400,000 orders, 50,000 customers with a skewed distribution, 4 statuses, 365 days) is extrapolated to 200 million orders of 2 KB:

| Candidate | Values in sample | Largest logical partition | Hot partition at 2,000 orders/s | Reads naming one partition | Problems |
|---|---|---|---|---|---|
| `/customerId` | 47,135 | 9.7 GB | 510 RU/s | 99% | none |
| `/status` | 4 | 305.3 GB | 20,000 RU/s | 60% | all three |
| `/createdDay` | 365 | 1.1 GB | 20,000 RU/s | 59% | hot partition, fan-out reads |
| `/id` | 400,000 | 0.0 GB | 0 RU/s | 59% | a customer's list fans out |

The largest customer's 9.7 GB is the number to watch: when one customer approaches 20 GB, a hierarchical partition key (`["/customerId", "/orderYear"]`, which the emulator also accepts) splits it.

**Request units** (`cosmos_lesson/ru.py`). Rules of thumb (point read 1 RU per KB, write about 5 RU per KB, queries a few RU per partition touched) turn the everyday peak (200 new orders a second; the sale day in the table above has ten times that) into a budget: 7,575 RU/s, provisioned at 9,100 RU/s with 20% headroom, **$531.44 a month**, or about **$153.30** with autoscale if the peak lasts two hours a day. Autoscale takes its maximum in steps of 1,000 RU/s, so it is set to 10,000. Measure real charges from `x-ms-request-charge`; the emulator reports 1 RU for everything.

**Writers** (`cosmos_lesson/repo.py`):

```python
self.c.execute_item_batch([("create", (order,)), ("create", (event,))], partition_key=customer)

self.c.replace_item(order["id"], updated, etag=order["_etag"], match_condition=MatchConditions.IfNotModified)

self.c.patch_item(order_id, partition_key=customer,
                  patch_operations=[{"op": "incr", "path": "/payments", "value": 1}])
```

The batch is the transactional outbox inside one partition: the event lives next to the order (same `customerId`), so both commit or neither does, and a change feed processor publishes events to Service Bus afterwards. The etag replace fails with 412 for a writer that read an older version; `move_with_retry` re-reads and re-checks the transition, so a retry never turns `PAID` into `CANCELLED` blindly. Patch needs no etag because the increment happens on the server.

## Run it

```bash
make keys         # the partition key comparison
make budget       # RU/s and monthly cost
make cosmos-up    # optional: the emulator on :8081; the tests otherwise start their own
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_azure_cosmos_design.py` | unit | the container definition is clean; ORDER BY parsing and composite index direction rules (all reversed also works); 5 container rules; `/customerId` is the only candidate without problems; RU rules of thumb; the 400 RU/s floor, headroom and autoscale steps |
| `tests/unit/test_azure_cosmos_repo.py` | unit | the repository against an in-memory container: order and event in one batch, etag conflicts and retries, the patch increment, the queries it sends |
| `tests/regression/test_azure_cosmos_reports.py` | regression | the partition key report; the RU budget and its costs |
| `tests/integration/test_azure_cosmos_emulator.py` | integration | in the emulator: indexing policy applied; order and outbox together and once; a failed batch writes nothing; ids are unique per partition only; etag stops the second writer; 4 concurrent writers make one transition; 10 concurrent patches count 10; single-partition newest-first query; cross-partition query by status; items over 2 MB refused (413); a TTL container |

**What the emulator does not show.** Request charges (always 1), throttling (429), physical partitions and splits, paging (`max_item_count` is not honoured), consistency levels and multi-region behaviour. The partition and RU analysis covers those as models.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Hot partition: 429s with spare throughput | `/status` and `/createdDay` in the key report | a key with many values that the hot reads use; hierarchical keys for big tenants |
| Logical partition reaches 20 GB | largest partition column | hierarchical partition key, or move old orders out |
| Lost update | `test_etag_stops_the_second_writer` | replace with `IfNotModified`; re-read and re-check on 412 |
| Order without its event | `test_a_failed_batch_writes_nothing` | transactional batch in one partition (outbox) |
| Counter drift under concurrency | `test_patch_increments_on_the_server_without_lost_updates` | `patch` with `incr` |
| ORDER BY on two properties fails | composite index rule in `check_container` | composite index per ORDER BY |
| RUs wasted indexing unused paths | `/lines/*` rule | exclude what is never filtered or sorted on |
| Item too large | `test_items_over_2_mb_are_refused` | store big payloads in Blob Storage, keep a reference |

## Real-world notes

- **Consistency.** Session consistency (the default) gives each client its own writes back; strong consistency across regions costs latency and RUs. Teams use session for user-facing paths and eventual for analytics reads.
- **Change feed** is how teams build read models, publish outbox events and copy data to search; the change feed processor keeps leases in a separate container.
- **Autoscale vs manual vs serverless.** Autoscale scales between 10% and the maximum and bills the hour's peak at 1.5x; it wins for spiky load. Manual wins for flat load. Serverless (per million RU) wins for small or development workloads.
- **Identity.** Data-plane RBAC with the built-in Data Contributor role and `disableLocalAuth: true` removes account keys, as in lesson 01.
- **Partition key changes** need a new container and a copy (container copy jobs or the change feed); there is no in-place change, which is why the key is chosen from data first.
