# Azure Functions: the orders API in the Python v2 model, tested as plain Python and in the real Functions host

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure--cloud-azure-03-functions.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)

Author: Animesh Kumar Dubey

> Python 3.13, azure-functions 2.4.0, the Functions host image `mcr.microsoft.com/azure-functions/python:4.1056.250-2-python3.13`, Azurite 3.38.0, azure-storage-blob 12.31.1 and azure-storage-queue 12.18.2 for the test's own checks, pytest 9.2.0. No Azure subscription. `make test` from inside this folder (24 unit and regression tests, 6 integration tests; the integration tests build the image, about 1 minute the first time).

Builds on [02-blob-storage](../02-blob-storage/) (blobs and etags) and leads to [04-service-bus](../04-service-bus/) (a broker with sessions and dead-lettering instead of a storage queue). Equivalents: [aws/03-lambda-and-api-gateway](../../aws/03-lambda-and-api-gateway/), [gcp/03-cloud-functions](../../gcp/03-cloud-functions/). Related in engineering-tutorials: [system-design/architectures/serverless](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/serverless) and [system-design/messaging/dead-letter-queues](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/dead-letter-queues).

![A client POSTs to create_order, which answers 202 and puts an event on the order-events queue with an output binding; store_order is triggered by the queue and writes orders/id.json with a blob output binding; get_order reads the blob with an input binding; nightly_report runs on a timer; failed messages go to order-events-poison after 5 dequeues](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
sequenceDiagram
  participant C as client
  participant H as create_order (HTTP)
  participant Q as queue order-events
  participant S as store_order (queue trigger)
  participant B as blob orders/{id}.json
  participant G as get_order (HTTP)
  C->>H: POST /api/orders (x-functions-key, Idempotency-Key)
  H->>Q: events.set(order.created)  [queue output binding]
  H-->>C: 202 {"id"}, Location /api/orders/{id}
  Q->>S: message (base64), dequeueCount 1
  S->>B: doc.set(...)  [blob output, {id} from the message]
  Note over Q,S: an exception: message visible again after 10 s, after 5 dequeues to order-events-poison
  C->>G: GET /api/orders/{id}
  G->>B: [blob input binding]
  G-->>C: 200 document, or 404 when the binding gives no content
```

## The problem

A Functions app looks easy to test: each function is a Python function. The team's first version had 100% unit test coverage and still failed on its first deploy:

- **The host, not Python, loads the app.** The Python worker indexes the decorators and checks each binding's annotation. `doc: str | None` on the blob input passed every unit test and failed in the host with `FunctionLoadError: binding doc has invalid non-type annotation str | None` (this lesson's integration test found exactly that). Every function in the app was down, not only `get_order`.
- **Synchronous work in the HTTP function.** Writing the order inline made the POST as slow as storage on a bad day; with a 230 s HTTP limit on the platform's front end, retries piled up. Accept, queue, return `202`.
- **Retries make duplicates.** A client retries a POST after a timeout; without an idempotency key, two orders.
- **Poison messages.** A message that always fails is retried `maxDequeueCount` times (default 5), then moved to `<queue>-poison`, where nobody looks unless something alerts on it.
- **Keys in settings files.** `local.settings.json` with a real storage connection string ended up in a repository.

## When to use it and when not to

**Use it when**

- Work is event-driven: HTTP requests, queue messages, blob changes, timers; bursts with idle time between.
- Bindings cover the plumbing (queues, blobs, Service Bus, Cosmos DB, Event Hubs) so the code is the decision, not the SDK calls.
- Flex Consumption or Premium plans meet the latency needs (always-ready instances avoid cold starts).

**Do not use it when**

- Requests are long-running or need connections held open for minutes: Container Apps or AKS.
- Steady high load all day: a container platform is cheaper per request.
- You need fine control over the HTTP server (middleware, streaming protocols): Container Apps with the orders service itself ([06](../06-container-apps/)).

## Requirements

**Functional**

- `POST /api/orders` validates the orders contract (item 1-100 characters, quantity 1-1000 and not a boolean, no unknown fields), answers `202` with `Location`, and queues `order.created`.
- The same `Idempotency-Key` gives the same id, so a retry overwrites the same blob instead of creating an order.
- `store_order` writes `orders/{id}.json`; a bad message raises, is retried, and ends in `order-events-poison`.
- `GET /api/orders/{id}` answers the document or `404`; calls without a key are `401`.

**Non-functional (`host.json`, checked by unit tests)**

- Extension bundle `[4.*, 5.0.0)`: minor updates, no major surprises.
- `functionTimeout` 5 minutes (at most 10 on Consumption); `maxDequeueCount` 5, `visibilityTimeout` 10 s between retries.
- Application Insights sampling never drops requests or exceptions.
- The app's dependency (`azure-functions==2.4.0`) is pinned; only `local.settings.example.json` with `UseDevelopmentStorage=true` is committed.

## How it works

**Decorators are configuration** (`function_app.py`):

```python
@app.function_name("store_order")
@app.queue_trigger(arg_name="msg", queue_name="order-events", connection=STORAGE)
@app.blob_output(arg_name="doc", path="orders/{id}.json", connection=STORAGE)
def store_order(msg: func.QueueMessage, doc: func.Out[str]) -> None:
    doc.set(logic.order_document(msg.get_body().decode()))
```

`{id}` in the blob path is a **binding expression**: for a JSON queue message, the host reads the `id` property. `connection` names an app setting, never a connection string. The decorators turn into the `function.json` the host uses; the regression golden stores it for all four functions.

**Logic without bindings** (`orders_fn/logic.py`). `parse_order`, `order_id`, `created_event` and `order_document` import nothing from Azure. `order_id` is `sha256(Idempotency-Key)[:16]`, so a retried POST produces the same event and the same blob name; without a key it is random.

**Unit tests call the user function** (`tests/unit/fake_bindings.py`). `indexed(app)` returns the app's functions (`get_functions()` validates names and may run only once per app, and the host calls it too); `f.get_user_function()` is the plain Python function, called with a real `func.HttpRequest` and an `Out` stand-in. A further unit test now checks every binding annotation is a plain type, the rule the host enforced.

**The integration test runs the host** (`Dockerfile`, `tests/integration/test_azure_functions_in_host.py`). The image is the official Python 3.13 host plus the app in `/home/site/wwwroot`. The test starts full Azurite (blob, queue, table) on a Docker network, mounts a `host.json` with a per-run master key at `/azure-functions-host/Secrets` (`AzureWebJobsSecretStorageType=files`), and overrides one `host.json` value through the environment (`AzureFunctionsJobHost__extensions__queues__visibilityTimeout=00:00:01`) so the poison test takes seconds, not a minute.

## Run it

```bash
make functions    # the function.json of each function
make image        # orders-func:dev
make test
```

To run it by hand: `docker run -p 8080:80 -e AzureWebJobsStorage="<Azurite connection string>" orders-func:dev`, then read the generated master key from `/azure-functions-host/Secrets/host.json` in the container, or use Azure Functions Core Tools (`func start`) with `local.settings.json` copied from the example.

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_azure_functions_app.py` | unit | four functions with their triggers; POST answers 202 and queues the event; 10 invalid bodies are 400 with nothing queued; idempotent ids; queue event to document; a bad event raises (so the host retries); GET 200, or 404 when the blob is missing or still empty; binding annotations are types the worker accepts |
| `tests/unit/test_azure_functions_settings.py` | unit | extension bundle range; timeout and retry bounds; sampling keeps requests and exceptions; pinned app requirements; blob paths use `{id}`; no committed `local.settings.json` |
| `tests/regression/test_azure_functions_bindings.py` | regression | the `function.json` of every function |
| `tests/integration/test_azure_functions_in_host.py` | integration | in the Functions host with Azurite: the host indexes all four functions; no key is 401; POST flows through the queue into a blob and GET reads it; three retries with one key are one order and one blob; 400 and 404; a poison message reaches `order-events-poison` after the retries |

**What is not tested here.** Scale-out, cold starts and plan limits (Flex Consumption, Premium), Application Insights, and the timer's schedule firing (the timer function is checked as a binding and as code). Azurite 3.38's queue service rejects azure-storage-queue 12.18's newest API version, so the test's Azurite runs with `--skipApiVersionCheck`; the calls the test makes are unchanged across those versions.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| The host cannot load the app (one bad annotation takes every function down) | found by the integration test; now `test_binding_annotations_are_types_the_python_worker_accepts` | run the app in the host image in CI, not only unit tests |
| Slow storage makes POST slow | 202 and a queue instead of writing inline | accept, queue, process asynchronously |
| Duplicate orders on retry | `test_a_retry_with_the_same_key_is_the_same_order` | derive the id from the idempotency key |
| A message fails forever | `test_a_poison_message_ends_in_the_poison_queue` | `maxDequeueCount`; alert on the poison queue's length; a tool to re-queue after the fix |
| Unauthenticated calls | `test_calls_without_a_key_are_refused` | `AuthLevel.FUNCTION` at least; Entra ID authentication (Easy Auth) or API Management in front for real users |
| A function runs past the plan's limit | `functionTimeout` check | keep work short; Durable Functions for long workflows |
| Secrets committed with local settings | `test_secrets_never_live_in_committed_settings` | commit an example only; identity-based connections (`AzureWebJobsStorage__accountName` + managed identity) in Azure |

## Real-world notes

- **Identity-based connections.** In Azure, set `AzureWebJobsStorage__accountName` (and `__credential: managedidentity` for a user-assigned identity) instead of a connection string; the bindings then use lesson 01's managed identity with `Storage Blob Data Owner` and `Storage Queue Data Contributor` on the host's account.
- **Flex Consumption** is the default plan for new Python apps: per-function scaling, always-ready instances, VNet integration. The `functionTimeout` and scaling settings differ per plan; check them when moving.
- **Durable Functions** handle fan-out/fan-in, human approval steps and long workflows with checkpoints in storage, instead of chains of queues.
- **Deployment.** Teams deploy a zip (`func azure functionapp publish` or `Azure/functions-action`) for code-only apps, and a container like this lesson's image when they need system packages or a fixed runtime.
- **Observability.** Log structured JSON (as `create_order` does) and use Application Insights' operation id to follow one order from the HTTP request through the queue to the blob.
