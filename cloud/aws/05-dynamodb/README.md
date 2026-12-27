# DynamoDB: a single-table design for orders, written from the access patterns, with transactions and optimistic locking

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws--cloud-aws-05-dynamodb.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)

Author: Animesh Kumar Dubey

> Python 3.13, boto3 1.45.3, Moto 5.2.7 in Docker, pytest 9.2.0. No AWS account. `make test` from inside this folder (26 unit and regression tests, 8 integration tests).

Builds on [03-lambda-and-api-gateway](../03-lambda-and-api-gateway/) (a first, one-entity table with an idempotency record) and [04-sqs-and-sns](../04-sqs-and-sns/) (a conditional write as a claim). Equivalents: [azure/05-cosmos-db](../../azure/05-cosmos-db/), [gcp/05-firestore](../../gcp/05-firestore/). Related in engineering-tutorials: [system-design/databases/sql-vs-nosql](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/sql-vs-nosql), [system-design/databases/indexing-at-scale](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/indexing-at-scale) and [system-design/databases/cap-consistency-levels](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/cap-consistency-levels).

![One table with PK and SK: customer profile and order summaries under CUSTOMER#c, order header and lines under ORDER#id; GSI1 indexes orders by status and time; GSI2 is sparse and holds only flagged orders; writes are transactions with a version check](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  R[OrdersRepo] -- "TransactWriteItems: header + lines + summary + orderCount" --> T[(orders table PK/SK)]
  R -- "Query PK=ORDER#id" --> T
  R -- "Query PK=CUSTOMER#c, newest first, cursor" --> T
  T -. "GSI1PK=STATUS#s, GSI1SK=createdAt#id" .-> G1[(GSI1 INCLUDE)]
  T -. "GSI2PK=FLAGGED (only flagged items)" .-> G2[(GSI2 KEYS_ONLY, sparse)]
  R -- "Query GSI1 status since time" --> G1
  R -- "Query GSI2" --> G2
```

## The problem

A team moves orders from PostgreSQL to DynamoDB table by table: `customers`, `orders`, `order_lines`. Then:

- **Joins become round trips.** "Show order 42 with its lines" is two `GetItem`/`Query` calls; "a customer's orders with totals" is 1 + N calls. At 20 orders per page, 21 requests and 21 x the latency.
- **Scans for everything else.** "All orders still NEW" has no key to query, so it becomes a `Scan` with a filter. On a 10 GB table that reads 10 GB (about 1.3 million read units at 8 KB each for eventually consistent reads) to return 50 items, and it gets slower every month.
- **Lost updates.** Two workers read the order (status NEW), one sets PAID, the other CANCELLED; the last write wins and the payment is lost. There is no row lock to take.
- **Half-written orders.** The header is written, the process dies before the lines: an order with no lines, forever.
- **Leaky pagination.** `LastEvaluatedKey` handed to clients as JSON exposes keys and lets a client page through someone else's partition by editing it.

## When to use it and when not to

**Use it when**

- The access patterns are known and stable, and each one can be a key lookup or a range query.
- You need predictable single-digit millisecond latency at any size, and no servers or connection pools.
- Traffic is spiky (on-demand capacity) or very large (partitions scale out without a migration).

**Do not use it when**

- Queries are ad hoc or analytical (reporting, "any column" search): use a relational database, or export to S3 and query there.
- The access patterns are still changing every week: every new pattern may need a new index or a backfill.
- You need multi-item transactions over more than 100 items, or strong consistency on global secondary indexes (GSIs are always eventually consistent).

## Requirements

**Functional (the access patterns, `ACCESS_PATTERNS` in `orders_table/model.py`)**

| Pattern | Index | Key condition |
|---|---|---|
| customer profile and orders, newest first | table | `PK = CUSTOMER#<c>` |
| a customer's orders, paginated | table | `PK = CUSTOMER#<c> AND begins_with(SK, ORDER#)` |
| one order with its lines | table | `PK = ORDER#<id>` |
| orders in a status, oldest first | GSI1 | `GSI1PK = STATUS#<s>` |
| orders created in a status since a time | GSI1 | `GSI1PK = STATUS#<s> AND GSI1SK >= <time>` |
| flagged orders (sparse index) | GSI2 | `GSI2PK = FLAGGED` |

- Placing an order writes header, lines, the customer's summary and the customer's `orderCount` together or not at all.
- Status changes follow `NEW -> PAID -> SHIPPED`, `NEW|PAID -> CANCELLED`; a writer that read an old version gets a conflict, never overwrites.
- Pagination cursors are opaque, signed and bound to one query.

**Non-functional (`table.json`, checked by the unit tests)**

- On-demand billing, server-side encryption, deletion protection.
- Every attribute in `AttributeDefinitions` is a key of the table or an index (DynamoDB rejects the others), and every access pattern names an index that exists.
- GSI1 projects only what list views need (`INCLUDE`), GSI2 only keys.
- Items stay far below the 400 KB item limit (an order header is under 400 bytes).

## How it works

**Item collections** (`orders_table/model.py`). The key design is in the module's docstring:

| Entity | PK | SK |
|---|---|---|
| Customer | `CUSTOMER#<c>` | `#PROFILE` |
| Order summary | `CUSTOMER#<c>` | `ORDER#<createdAt>#<orderId>` |
| Order header | `ORDER#<id>` | `#META` |
| Order line | `ORDER#<id>` | `LINE#<nnn>` |

`#` sorts before letters, so one `Query` on `PK = ORDER#42` returns the header first and then the lines in order. Timestamps are fixed-width ISO 8601 UTC, so string order is time order and `ScanIndexForward=False` gives newest first. That also turns the collection around: read newest first, the customer's profile is its last item. One query still returns both when you read the whole collection; with a page limit the profile is not on the first page, so read it with its own `GetItem`. The summary duplicates `total` and `status` under the customer, so the order list is one query, not 1 + N. Duplication is the price; the transaction below keeps the copies in step.

**Placing an order** (`orders_table/repo.py`):

```python
ops = [{"Put": {..., "Item": it, "ConditionExpression": "attribute_not_exists(PK)"}} for it in items]
ops.append({"Update": {..., "Key": {"PK": customer_pk(c), "SK": "#PROFILE"},
                       "UpdateExpression": "ADD orderCount :one",
                       "ConditionExpression": "attribute_exists(PK)"}})
self.client.transact_write_items(TransactItems=ops)  # up to 100 items, all or nothing
```

An unknown customer fails the last condition and nothing is written (`test_transaction_is_all_or_nothing`). The limit of 100 items leaves room for 97 lines, because the header, the summary and the counter need three. Transactions cost twice the write units of plain writes; use them where a half-write is a bug, not everywhere.

**Optimistic locking.** The header carries `version`. `update_status` updates header and summary in one transaction with `ConditionExpression: version = :v` and `SET version = version + :one`. A writer with a stale version gets `TransactionCanceledException`, raised as `Conflict`. `change_status` re-reads and retries up to 5 times; the re-read may show the move is no longer legal (someone already paid), which raises `IllegalTransition` instead of overwriting. Ten threads racing NEW -> PAID produce exactly one transition and `version == 2`.

**Indexes.** GSI1 changes key when status changes (`SET GSI1PK = STATUS#PAID`), so DynamoDB moves the item from one status partition to the other. GSI2 is **sparse**: only items with `GSI2PK` appear in it, so `flag()` sets it and `unflag()` removes it; the index stays as small as the set of flagged orders.

**Cursors.** `to_cursor` signs `{"q": query_id, "k": LastEvaluatedKey}` with HMAC-SHA256 (16 bytes) and base64url-encodes it; `from_cursor` rejects modified cursors and cursors from another query (another customer's list).

## Run it

```bash
make test                 # Moto is started in Docker by the tests
make moto-up              # or keep one running on :5000 between runs
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_aws_dynamodb_model.py` | unit | every access pattern uses an index that exists with defined keys; no attribute defined without being a key; on-demand, encrypted, protected; sort keys sort by time and put the parent first; items per order; the status machine; cursor round-trip and tamper detection; item size |
| `tests/unit/test_aws_dynamodb_repo_inprocess.py` | unit | the repository on Moto inside the test process: every write and read once; `flagged` reads all pages; newest first the profile comes last; an order has at most 97 lines |
| `tests/regression/test_aws_dynamodb_items.py` | regression | the exact items one order writes; the access pattern table |
| `tests/integration/test_aws_dynamodb_moto.py` | integration | in Moto: one order is one query, header first; transactions are all or nothing; newest-first pagination with cursors; status index with a time range; optimistic lock, one writer wins and the summary moves with it; 10 concurrent writers never lose an update; illegal transitions refused; the sparse index holds only flagged orders |

**What Moto does not show.** Throttling, hot partitions, GSI replication lag (Moto's indexes are immediately consistent; real GSIs lag by milliseconds to seconds), and capacity unit costs.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Lost update between two writers | `test_optimistic_lock_one_writer_wins` | version condition on every write |
| Half-written order | `test_transaction_is_all_or_nothing` | one transaction for all items of a write |
| Retry storm after conflicts | `change_status` stops after 5 attempts | bounded retries with jitter; contention means a hot item, not bad luck |
| Status query becomes a Scan | the access pattern test fails if an index is missing | design indexes from the patterns before writing code |
| Hot partition: one `STATUS#NEW` partition takes every new order | not visible in Moto | shard the GSI key (`STATUS#NEW#<0-9>`) and query the shards in parallel when write rate per status is high (each partition takes about 1,000 writes per second) |
| Client edits a cursor | `test_cursor_round_trip_and_tamper_detection` | sign cursors; bind them to the query |
| Reading a GSI right after a write misses the item | not visible in Moto | read your own write from the table, not the index |

## Real-world notes

- **Start from the access patterns, not the entities.** Teams write the pattern table first (as `ACCESS_PATTERNS` here) and review it like an API; a pattern that is not on the list is a design change.
- **Single table or several.** One table keeps related items in one collection and one query; several tables are easier to reason about, to export and to give separate IAM, backup and stream consumers. Many teams use one table per service, not one per company.
- **Streams for the other views.** DynamoDB Streams (or Kinesis) feed search indexes, analytics and the order summary itself, if eventual consistency is acceptable there instead of a transaction.
- **TTL** deletes items for free, typically within a few days of the timestamp; it is how the idempotency records in lesson 03 expire.
- **PITR and backups** are per table; `DeletionProtectionEnabled` stops a pipeline from deleting production by mistake.
