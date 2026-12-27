# Firestore: transactions for order invariants, batched writes, paged queries and the composite indexes they need

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp--cloud-gcp-05-firestore.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

Author: Animesh Kumar Dubey

> Python 3.13, google-cloud-firestore 2.34.3, the Firestore emulator from `gcr.io/google.com/cloudsdktool/google-cloud-cli:596.0.1-emulators` in Docker, pytest 9.2.0. No Google Cloud project. `make test` from inside this folder (22 unit and regression tests, 8 integration tests, about 15 seconds).

Builds on [04-pubsub](../04-pubsub/) (the outbox relay publishes there). Equivalents: [aws/05-dynamodb](../../aws/05-dynamodb/), [azure/05-cosmos-db](../../azure/05-cosmos-db/). Related in engineering-tutorials: [system-design/databases/sql-vs-nosql](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/sql-vs-nosql), [system-design/databases/indexing-at-scale](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/indexing-at-scale) and [system-design/patterns/transactional-outbox](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/transactional-outbox).

![Placing an order is a transaction that creates orders/{orderId} and its outbox event and increments the customer's openOrders counter; a status change is a transaction that reads and checks the transition; archiving uses batched writes of 500 per commit. A customer's orders are read with customerId and createdAt descending and cursor paging; orders in a status with status and createdAt descending; the outbox relay uses a collection group query on published and createdAt](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  subgraph TX["transaction: place order"]
    R1["read orders/o-1 (must not exist)"] --> W1["create orders/o-1"]
    W1 --> W2["create orders/o-1/outbox/o-1-created"]
    W2 --> W3["customers/c-1.openOrders += 1"]
  end
  TX --> Q1["customerId == c-1<br/>order by createdAt desc<br/>index (customerId, createdAt DESC)"]
  W2 --> Q2["collection group outbox<br/>published == false order by createdAt<br/>index (published, createdAt) COLLECTION_GROUP"]
```

## The problem

The first version wrote documents one call at a time and let the console suggest indexes after errors:

- **Duplicate orders.** Two retries of the same request both "checked then wrote" and created two orders; the customer's open-order counter drifted.
- **Order without its event.** The process died between writing the order and writing the event, so nothing downstream heard of it.
- **Lost status changes.** A payment and a cancellation raced; the cancellation overwrote `PAID`.
- **Index file by trial and error** (`config/first-draft.indexes.json`): 10 findings. Three composite indexes served no query (each still costs every write), four queries had no index (they fail with `FAILED_PRECONDITION` in production, but pass in the emulator), and `status` was exempted from indexing while three queries filter on it.

## When to use it and when not to

**Use it when**

- Data is document-shaped and read by key or by a few known query shapes, with real-time listeners for apps and serverless scaling to zero.
- Transactions touch a handful of documents (an order, its event, a counter).

**Do not use it when**

- Queries are ad hoc, aggregate heavily or join: BigQuery for analytics, Cloud SQL or AlloyDB for relational work.
- One document is written more than about once per second (a global counter): shard it, or use a different store.
- Writes are very high-throughput time series keyed by time: Bigtable.

## Requirements

**Functional**

- An order is created once, together with its `order.created` outbox event and the customer's counter, or not at all.
- Status changes follow `NEW → PAID → SHIPPED`, `NEW → CANCELLED`, `PAID → REFUNDED`; racing changes produce exactly one winner.
- A customer's orders page newest first with cursors; operations lists orders in a status; the relay reads unpublished events across all orders.

**Non-functional (`config/queries.yaml`, `config/firestore.indexes.json`, `firestore_lesson/indexes.py`)**

- Every query shape has its composite index; no composite index without a query; large or unqueried fields (`lines`, `note`) exempt from indexing; outbox events expire by TTL after 7 days.

## How it works

**Transactions** (`firestore_lesson/repo.py`) read first, then write; Firestore retries the function when a document it read changed before commit:

```python
@firestore.transactional
def run(tx):
    if ref.get(transaction=tx).exists:
        raise Conflict(...)                  # raising aborts: nothing is written
    tx.create(ref, {...})                    # order
    tx.create(event, {...})                  # outbox event, same commit
    tx.set(cust, {"openOrders": firestore.Increment(1)}, merge=True)
```

`move()` reads the status inside the transaction and checks the transition table, so of a racing pay and cancel exactly one commits; the other re-runs, sees the new status and raises `Conflict`.

**Batched writes** commit atomically without reads; `archive()` commits 500 at a time. Firestore no longer caps a batch at 500 writes, but a commit must stay under 18 MiB and holds its documents until it finishes; for millions of writes, `BulkWriter` parallelises and throttles.

**Which queries need composite indexes** (`firestore_lesson/indexes.py`). Firestore indexes every field on its own, which serves single-field queries and equality-only queries on several fields (index merging). A query that combines equality on some fields with a range or order on another needs a composite index: equality fields first in any order, then the order-by fields in their exact directions, then a range field the query does not order by. Collection group queries need a `COLLECTION_GROUP` index. `check()` applies this to every query in `queries.yaml`:

| Query | Index needed |
|---|---|
| one order | none (get by id) |
| a customer's orders, newest first | `customerId`, `createdAt DESC` |
| orders in a status, newest first | `status`, `createdAt DESC` |
| a customer's paid orders, largest first | `customerId`, `status`, `totalCents DESC` |
| a customer's orders in a status | none (equalities merge) |
| orders since a time | none (one field) |
| unpublished outbox events, oldest first | `published`, `createdAt` (collection group) |

## Run it

```bash
make indexes                               # what each query needs; the lesson file: no problems
make indexes FILE=first-draft.indexes      # the first draft's 10 findings
make firestore-up                          # optional: an emulator on :8080
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_gcp_firestore_indexes.py` | unit | the lesson's index file covers every query and has nothing extra; 5 shapes need no composite; equality + order; a range field that is not ordered by comes last; two range fields; array fields; direction and scope must match; equality fields in any order; the first draft's 10 findings; final states |
| `tests/regression/test_gcp_firestore_reports.py` | regression | the index each query needs; the first draft's findings |
| `tests/integration/test_gcp_firestore_emulator.py` | integration | in the emulator: order, outbox event and counter written together, a repeat writes nothing; 3 racing creates, one winner; a counter under 3 concurrent writers; guarded transitions with history; racing pay/cancel/pay, one winner and a consistent counter; 1,050 orders archived in 3 batches; 25 orders paged newest first with cursors; status query and the outbox collection group query |

**What the emulator does not do.** It runs every query without checking indexes (hence the static checker), does not apply TTL deletion, and its locking is coarser than the service's: concurrency tests use 3 writers.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Duplicate order on retry | `test_three_racing_creates_one_wins` | read-then-create in a transaction, id from the idempotency key |
| Order without its event | `test_place_writes_order_outbox_and_counter_together` | outbox document in the same transaction |
| Lost status update | `test_racing_pay_and_cancel_one_wins` | read and check the transition inside the transaction |
| Query fails in production only | FX002 | composite index per query shape, deployed with the code |
| Writes slower and costlier than needed | FX003, exempt `lines` | delete unused indexes, exempt big or unqueried fields |
| Query silently unusable | FX001 | do not exempt a field you filter on |
| Hot document | counter in `customers/` | one counter per customer, sharded counters for global totals |

## Real-world notes

- **Hotspots.** Monotonically increasing document ids or indexed timestamps written at high rates concentrate writes; use random ids (the default) and ramp traffic up gradually (the "500/50/5" guidance: start at 500 writes per second and grow by 50% every 5 minutes).
- **Transactions on servers vs clients.** Server SDKs use pessimistic locking; mobile and web SDKs retry optimistically. Keep transactions short and few documents wide either way.
- **Point-in-time recovery and scheduled backups** are database settings; turn them on before the first incident, not after.
- **The relay.** A small Cloud Run job (or a Firestore trigger) reads unpublished outbox events, publishes them to Pub/Sub with the order id as ordering key, then marks them published; consumers stay idempotent because the relay can publish twice.
