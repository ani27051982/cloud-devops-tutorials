# Lambda behind API Gateway: the orders API as one function, idempotent writes, tested without Docker-in-Lambda

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws--cloud-aws-03-lambda-and-api-gateway.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)

Author: Animesh Kumar Dubey

> Python 3.13, boto3 1.45.3, Moto 5.2.7 in Docker, pytest 9.2.0; AWS SAM template format `2016-10-31`. No AWS account. `make test` from inside this folder (44 unit and regression tests, 4 integration tests, about 10 s).

Builds on [01-iam-least-privilege](../01-iam-least-privilege/) (the function's role) and leads to [05-dynamodb](../05-dynamodb/) (a real single-table design for the same orders). Equivalents: [azure/03-functions](../../azure/03-functions/), [gcp/03-cloud-functions](../../gcp/03-cloud-functions/). Related in engineering-tutorials: [system-design/architectures/serverless](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/serverless) (cold starts and per-request billing as a design choice) and [system-design/patterns/idempotency-keys](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/idempotency-keys).

![Orders API: a client calls the HTTP API with an Idempotency-Key, API Gateway sends payload 2.0 events to the orders-api function (python3.13 arm64, 512 MB, 10 s, 50 reserved), which writes to one DynamoDB table with a transaction; the tests call the same function through local_api.py](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
sequenceDiagram
  participant C as Client
  participant G as API Gateway (HTTP API)
  participant F as Lambda orders-api
  participant D as DynamoDB orders
  C->>G: POST /orders, Idempotency-Key: k1
  G->>F: event (payload 2.0), timeout 12 s
  F->>D: GetItem IDEMPOTENCY#k1 (consistent)
  D-->>F: not found
  F->>D: UpdateItem COUNTER ADD next_id 1
  F->>D: TransactWriteItems [ORDER#7, IDEMPOTENCY#k1] if not exists
  F-->>G: 201, Location /orders/7
  G-->>C: 201
  Note over C,G: client times out and retries with k1
  C->>G: POST /orders, Idempotency-Key: k1
  G->>F: event
  F->>D: GetItem IDEMPOTENCY#k1 -> order 7
  F-->>C: 200, the same order 7
```

## The problem

The orders API on containers needs at least two instances all day for availability, at 3 requests a minute at night and 300 a second at a lunchtime peak. A Lambda function bills only for invocations (per request and per GB-second) and scales by running more environments. The price is a set of problems containers do not have:

- **Timeouts that do not nest.** API Gateway's HTTP API gives up after at most 30 s. If the function's timeout is 60 s, the client gets a 503 from the gateway while the function keeps running and may still create the order. The client retries and creates a second one.
- **Retries everywhere.** Clients retry on timeouts, SDKs retry on 5xx, and the same POST arrives twice. Without an idempotency key, each retry is a new order.
- **Unbounded concurrency.** 1,000 concurrent executions (the default regional quota) against one table or database: a traffic spike becomes a database outage, and one function can starve every other function in the account.
- **Testing.** The function only ever sees JSON events. Running it "for real" locally needs Docker (`sam local`, Moto's `Invoke`) and still is not API Gateway.

This lesson writes the handler as a plain function of `(event, context)`, tests it with captured event fixtures, puts it behind an 80-line local stand-in for the HTTP API, and backs it with DynamoDB in Moto, including 8 concurrent retries with the same key.

## When to use it and when not to

**Use it when**

- Traffic is spiky or low on average: bursts that would need minutes of autoscaling, or long idle periods.
- Requests are short (well under the gateway's 30 s) and stateless between invocations.
- You want per-route throttling, auth (JWT authorizers, IAM) and access logs without running a proxy.

**Do not use it when**

- Steady high throughput: at a few hundred requests per second all day, containers are cheaper per request.
- Latency budgets cannot absorb a cold start (hundreds of milliseconds for Python with boto3; more with heavy dependencies) and provisioned concurrency is too expensive for the traffic.
- Work runs longer than 15 minutes, needs long-lived connections (WebSockets have their own API type), or keeps large in-process caches.
- Each request opens a relational database connection: use RDS Proxy, or a data store with an HTTP API like DynamoDB.

## Requirements

**Functional**

- `GET /orders`, `POST /orders`, `GET /orders/{id}` as in `apps/orders/contract.md`: `item` 1-100 characters, `quantity` an integer 1-1000 (not a boolean, not a string), unknown fields rejected, `201` with `Location`, `400`/`404`/`405` with a JSON error.
- Both payload formats: HTTP API 2.0 (`requestContext.http.method`, `rawPath`) and REST API 1.0 (`httpMethod`, `path`), with base64 bodies.
- `Idempotency-Key`: the same key returns the same order with `200`, also when retries race.
- Unique, increasing integer ids from an atomic counter.
- JSON log lines with the request id.

**Non-functional (set in `template.yaml`, checked by `test_aws_lambda_template.py`)**

- Lambda timeout 10 s < integration timeout 12 s < HTTP API maximum 30 s.
- python3.13 on arm64 (Graviton: about 20% cheaper per GB-second than x86), 512 MB, active tracing, JSON log format.
- Reserved concurrency 50; route throttling 400 requests per second, burst 400: above the 300 a second of the lunchtime peak, far below what would hurt the table.
- On-demand table with TTL (idempotency records may go after 24 h), point-in-time recovery and encryption; log groups with 30-day retention.

## How it works

**One handler, two payloads** (`orders_lambda/handler.py`, `parse_event`):

```python
if event.get("version") == "2.0":
    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath") or event["requestContext"]["http"]["path"]
else:
    method, path = event["httpMethod"], event["path"]
```

The response is the proxy format both APIs understand: `statusCode`, `headers`, a **string** `body`, `isBase64Encoded`. Returning a dict as `body` is the most common first bug: a REST API answers 502 ("malformed Lambda proxy response").

**Warm state.** `store()` builds the boto3 resource on first use and keeps it in a module global. Every invocation in the same execution environment reuses the HTTP connection pool, so only a cold start pays for the TLS handshake. `reset()` exists for tests: it is what a new environment would see.

**Idempotent create** (`DynamoStore.create`). Read `IDEMPOTENCY#<key>` with a consistent read; if present, return that order with `200`. Otherwise take the next id (`UpdateItem ... ADD next_id :one`, atomic) and write the order and the key record in **one transaction**, both with `attribute_not_exists(pk)`. If two retries race, one transaction wins; the other gets `TransactionCanceledException`, re-reads the key record and returns the winner's order, with consistent reads, because an eventually consistent one may not see an order that is milliseconds old.

The exception alone does not say that a duplicate was found. Its `CancellationReasons` do: `ConditionalCheckFailed` on the key record means that the order exists, `TransactionConflict` only that another transaction touched the same item at that moment. In the second case nothing was written and nobody has won yet, and the AWS SDKs do not retry it, so the handler does (up to 5 attempts, with jitter). Any other reason is an error for the client, who may retry with the same key. The loser of a race has consumed a counter value, so ids can have gaps; they are unique, not dense. The key record carries `expires_at`, 24 hours ahead; the table's TTL deletes it some time after that, typically within a few days, so a key stays valid for at least a day.

**The local HTTP API** (`orders_lambda/local_api.py`, `make run`). A `ThreadingHTTPServer` turns each request into a 2.0 event (same keys as `events/apigw-http-post-order.json`, which is what API Gateway sends) and the proxy response back into HTTP. It is not API Gateway (no throttling, no authorizers), but it is real HTTP, real concurrency and the real event shape, with no Docker.

**The template** (`template.yaml`). SAM's `AWS::Serverless::Function` with three `HttpApi` events; `DynamoDBCrudPolicy` scoped to the table; `ReservedConcurrentExecutions: 50`. `orders_lambda/template.py` reads it with a YAML loader that understands `!Ref`, `!GetAtt` and `!Sub`, so tests can assert on it and the integration test can create the same function in Moto.

## Run it

```bash
make run                                            # http://127.0.0.1:3000/orders, in memory
curl -s -XPOST localhost:3000/orders -H 'Idempotency-Key: k1' -d '{"item":"book","quantity":2}'
make invoke EVENT=events/apigw-http-post-order.json # one event straight into the handler
make test
```

With an AWS account: `sam build && sam deploy --guided` deploys `template.yaml` as is.

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_aws_lambda_handler.py` | unit | create, read, list with HTTP API events; idempotent retry returns `200` and the same order; base64 bodies; REST 1.0 events; 8 validation cases from the contract; 400/404/405, also for bodies that are not UTF-8 and ids that only look like numbers; the local adapter's events have the fixtures' shape; JSON log lines carry the request id |
| `tests/unit/test_aws_lambda_dynamo_inprocess.py` | unit | the DynamoDB store on Moto inside the test process: a lost race returns the winner's order; a transaction conflict is tried again and never taken for a duplicate; replays use consistent reads; listing follows scan pages; concurrent creates in memory get their own ids |
| `tests/unit/test_aws_lambda_template.py` | unit | runtime, architecture, logging; timeouts nest (10 s < 12 s <= 30 s); reserved concurrency; a route throttle above the peak; routes equal the contract; table billing, TTL, PITR; every log group has a retention |
| `tests/regression/test_aws_lambda_responses.py` | regression | the exact proxy responses for a sequence of 7 events |
| `tests/integration/test_aws_lambda_moto.py` | integration | over real HTTP with DynamoDB in Moto: create, read, list; 30 concurrent creates get ids 1 to 30; 8 concurrent retries with one key create exactly one order; the function (zip, arm64, 512 MB, 10 s, reserved 50) and the HTTP API routes and 2.0 integration exist in Moto as the template describes |

**What is not tested here.** Moto's Lambda `Invoke` runs the function in a Docker container (`docker` inside the Moto container), which GitHub's runners could do but which adds minutes and a moving part; the lesson calls the handler in-process instead. API Gateway's own behaviour (throttling, authorizers, the 30 s cut-off) is not emulated; the template test checks the settings.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Lambda timeout longer than the gateway's | `test_timeouts_nest...` fails | function timeout < integration timeout <= 30 s |
| Client retry after a timeout creates a duplicate | `test_concurrent_retries_with_one_key_create_one_order` | idempotency key written in the same transaction as the order |
| Two creates read the same "max id" | ids come from `ADD next_id :one`; 30 concurrent creates give 1 to 30 | atomic counters or UUIDs, never read-then-write |
| `body` returned as a dict, or binary without `isBase64Encoded` | the regression golden shows every body is a string | always `json.dumps`; set the flag for binary |
| `"quantity": true` accepted as 1 (Python's `bool` is an `int`) | validation case `true` | reject `bool` explicitly |
| A traffic spike exhausts account concurrency | `ReservedConcurrentExecutions: 50` caps this function | reserve per function; throttle at the gateway |
| Cold starts on every deploy | not shown (needs AWS) | small packages, SnapStart for Python, or provisioned concurrency on the hot routes |

## Real-world notes

- **Powertools for AWS Lambda (Python)** packages the same idempotency pattern (`@idempotent` with a DynamoDB persistence layer, in-progress records and expiry), structured logging and tracing; this lesson writes it by hand to show what it does.
- **HTTP API or REST API.** HTTP APIs are cheaper per request and lower latency; REST APIs add API keys and usage plans, request validation, caching and WAF integration. The handler here accepts both payloads, so the choice can change later.
- **Concurrency is the scaling unit.** Required concurrency is roughly requests per second times average duration in seconds: 300 rps at 80 ms needs 24 environments. Reserved concurrency caps it; provisioned concurrency pre-warms it (billed whether used or not).
- **Do not chain functions synchronously.** A Lambda calling another Lambda and waiting pays for both and doubles the timeout problem; put SQS ([04-sqs-and-sns](../04-sqs-and-sns/)) or Step Functions between them.
