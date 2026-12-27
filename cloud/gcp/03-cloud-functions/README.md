# Cloud Functions: an HTTP function and a Pub/Sub event function for orders, run locally with functions-framework

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp--cloud-gcp-03-cloud-functions.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

Author: Animesh Kumar Dubey

> Python 3.13, functions-framework 3.10.3, google-cloud-pubsub 2.44.1, the Pub/Sub emulator from `gcr.io/google.com/cloudsdktool/google-cloud-cli:596.0.1-emulators` in Docker, pytest 9.2.0. No Google Cloud project: the functions run in functions-framework, the server Cloud Functions itself uses. `make test` from inside this folder (42 unit and regression tests, 4 integration tests, about 15 seconds).

Builds on [01-iam-and-service-accounts](../01-iam-and-service-accounts/) (the two service accounts) and leads to [04-pubsub](../04-pubsub/) (the topic and its subscriptions). Equivalents: [aws/03-lambda-and-api-gateway](../../aws/03-lambda-and-api-gateway/), [azure/03-functions](../../azure/03-functions/). Related in engineering-tutorials: [system-design/architectures/serverless](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/serverless) and [system-design/patterns/idempotency-keys](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/idempotency-keys).

![An API client posts an order with an Idempotency-Key through a load balancer (ingress internal-and-gclb) to create_order, which validates it, answers 202 with a Location and publishes order.created to the order-created topic with the attributes type and orderId and the customer id as ordering key. An Eventarc trigger with retry on delivers each message as a CloudEvent to on_order_created, which deduplicates by order id; a 500 means redeliver](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
sequenceDiagram
  participant C as client
  participant H as create_order (HTTP)
  participant T as topic order-created
  participant E as on_order_created (CloudEvent)
  C->>H: POST / {customerId, lines}, Idempotency-Key
  H->>H: validate, id = sha256(key)[:16]
  H->>T: publish order.created (attributes type, orderId)
  H-->>C: 202, Location /orders/{id}
  T->>E: CloudEvent messagePublished (at least once)
  alt new order id
    E->>E: reserve stock, remember id
  else seen before
    E->>E: acknowledge, skip
  else malformed
    E->>E: acknowledge, log rejected
  else dependency down
    E-->>T: 500, redeliver later
  end
```

## The problem

The first version (`deploy/first-draft.yaml`) was deployed from the console and hit 8 of the checks:

- **1st gen, `python39`, default service account.** One request per instance, an end-of-life runtime, and the Editor role through the default account.
- **Public and unauthenticated** with ingress `all`: anyone on the internet could create orders.
- **No `maxInstances`.** A retry storm scaled to hundreds of instances and exhausted the database's connections.
- **Timeout 540 s** for an API whose callers give up after 60 s: work continued after nobody was waiting.
- **Concurrency 80 on a fraction of a CPU**, which 1st gen does not have and 2nd gen refuses (more than one request at a time needs 1 CPU), and an API token in plain environment variables.

And in the code: a client retry created a second order; the event handler retried malformed messages forever and processed redelivered ones twice.

## When to use it and when not to

**Use it when**

- A small piece of code reacts to an HTTP call or an event (Pub/Sub, Cloud Storage, Eventarc) and the team does not want to build and run a container.
- Load is bursty or low and scale to zero matters.

**Do not use it when**

- The service has many routes, shared middleware or long-lived connections: a container on Cloud Run ([06-cloud-run](../06-cloud-run/)), which 2nd gen functions run on anyway.
- Work takes longer than the timeout (60 minutes HTTP, 9 minutes event-driven) or needs a GPU: Cloud Run jobs or Batch.
- Cold starts are unacceptable and `minInstances` costs more than an always-on service.

## Requirements

**Functional**

- `POST /` validates the order (1 to 50 lines, integer quantities and cents), answers 202 with `Location`, and publishes `order.created` with the attributes `type` and `orderId` and the customer id as ordering key, which the subscription in [04-pubsub](../04-pubsub/) filters and orders by; the same `Idempotency-Key` always gives the same id.
- `on_order_created` processes each order once per instance, even when Pub/Sub delivers its event twice or a retried POST publishes it twice, acknowledges malformed messages, and lets transient failures be retried.

**Non-functional (`gcf_lesson/checks.py`)**

- 2nd gen, a current Python runtime, a dedicated service account each, no unauthenticated public access.
- `maxInstances` always; HTTP timeout within what callers wait; at least 1 CPU when concurrency is above 1; secrets from Secret Manager; retry on for event triggers.

## How it works

**One source folder, two entry points** (`function/main.py`). Cloud Functions deploys `function/` and loads `main.py`; `--entry-point` picks the function:

```python
@functions_framework.http
def create_order(request): ...           # Flask request in, (body, status, headers) out

@functions_framework.cloud_event
def on_order_created(cloud_event): ...    # Pub/Sub message in cloud_event.data["message"]
```

The logic lives in `function/gcf_orders.py` with no HTTP or Pub/Sub in it. The Pub/Sub publisher is created once per instance and reused, because instances serve many requests. It needs the project id in `GOOGLE_CLOUD_PROJECT`, which the platform does not set, so `deploy/create-order.yaml` does. A failed publish pauses its ordering key in the client; `publish` resumes it, or that customer could not order again on this instance. No answer within 10 seconds is another case: with ordering on, the client keeps trying without end, so the key is not paused and the event may still arrive after the caller got its 500. The caller retries with the same `Idempotency-Key`, and the handler drops the second copy by its order id.

**At least once, safely.** `handle_created` returns `duplicate` for an order id it has handled, `rejected` for a payload that retrying cannot fix (logged at WARNING and acknowledged), and lets `Transient` escape so functions-framework answers 500 and Pub/Sub redelivers.

The key is the order id and not the Pub/Sub message id. Pub/Sub repeats a message under the same message id, but a client that retries its POST with the same `Idempotency-Key` makes `create_order` publish again: one order id, two message ids. A function that compares message ids reserves the stock twice.

The seen-set is per instance in this lesson, so a duplicate that reaches another instance runs again. Across instances it belongs in a store such as Firestore ([05-firestore](../05-firestore/)), as a claim that is *in progress* or *done*. A single create-only write before the work would lose the order when the function dies in the middle, because the redelivered event would look like a duplicate; [04-pubsub](../04-pubsub/) explains the steps.

**Deploy settings** (`deploy/*.yaml`) are checked and turned into `gcloud functions deploy` commands (`make deploy-commands`), so review happens on a file, not on console clicks.

## Run it

```bash
make serve           # terminal 1: create_order on :8080
make call            # terminal 2: 202 with an id
make serve-events    # on_order_created on :8081
make check
make deploy-commands
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_gcp_functions_logic.py` | unit | totals in cents; idempotent ids; 10 contract violations; event shape; duplicates run once; malformed messages acknowledged; a transient failure is retried and then processed once |
| `tests/unit/test_gcp_functions_entrypoints.py` | unit | both entry points through functions-framework's Flask app: 202 and Location, same key same id, problem responses (also for JSON nested too deeply), 405; with the variables of `deploy/create-order.yaml`, the event carries the attributes and the ordering key; a failed publish does not block the customer, and one without an answer is reported as a timeout; a CloudEvent processed then deduplicated, also when a retried POST published it under a second message id, malformed acknowledged, a transient failure answered with 500 and processed on redelivery |
| `tests/unit/test_gcp_functions_deploy.py` | unit | lesson settings clean; the first draft's 8 findings; current runtimes; retry rule; commands carry identity, limits, trigger and secret references; entry points exist |
| `tests/regression/test_gcp_functions_commands.py` | regression | the deploy commands; the first draft's findings |
| `tests/integration/test_gcp_functions_local.py` | integration | functions-framework processes over HTTP: the order's event lands in the Pub/Sub emulator with its attributes, ordering key and message id; contract and idempotency on the wire; a Pub/Sub CloudEvent processed, deduplicated and rejected as logged; a non-CloudEvent request refused (415) |

**What only Google Cloud shows.** Cold start time, Eventarc delivery and its retry schedule, IAM on the function (`run.invoker`), ingress settings and the deploy itself.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Duplicate orders on client retry | `test_retry_with_the_same_key_gets_the_same_id` | idempotency key → deterministic id |
| Event processed twice | `test_duplicate_delivery_runs_once` | dedupe by order id (in a shared store in production) |
| A retried POST publishes a second event | `test_the_event_of_a_retried_post_is_a_duplicate` | the order id as the key: the second event has its own message id |
| Poison message retried forever | `test_malformed_is_acknowledged_not_retried` | acknowledge and log what retrying cannot fix; dead-letter topic on the subscription ([04-pubsub](../04-pubsub/)) |
| Event lost on a transient error | GF006, `test_transient_failure_returns_an_error_so_pubsub_redelivers` | retry on, raise on transient errors |
| Downstream exhausted by scale-out | GF005 | `maxInstances` sized to the database's connections |
| Anyone can call it | GF004 | `--no-allow-unauthenticated`, internal ingress |
| Secret visible in the console | GF009 | `--set-secrets` from Secret Manager |

## Real-world notes

- **Cold starts.** Import heavy clients lazily or once per instance, keep `minInstances: 1` for latency-sensitive APIs, and keep the deployed folder small.
- **2nd gen is Cloud Run.** The function becomes a Cloud Run service; concurrency, CPU and revisions behave as in [06-cloud-run](../06-cloud-run/), and `gcloud run services describe` shows it.
- **Eventarc retries** with exponential backoff for up to 24 hours; pair retry with a dead-letter topic and an alert on its backlog.
- **Structured logs.** JSON on stdout with `severity` and `message` becomes a structured entry in Cloud Logging, searchable by field.
