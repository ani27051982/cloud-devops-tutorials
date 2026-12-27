# Service Bus: peek-lock, dead-lettering, duplicate detection and sessions, as one scenario suite run on two brokers

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure--cloud-azure-04-service-bus.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)

Author: Animesh Kumar Dubey

> Python 3.13, azure-servicebus 7.15.0, the Service Bus emulator `mcr.microsoft.com/azure-messaging/servicebus-emulator:2.0.1` with `mcr.microsoft.com/mssql/server:2022-CU27-ubuntu-22.04` (opt-in, see below), pytest 9.2.0. No Azure subscription. `make test` from inside this folder (30 unit and regression tests; 8 integration tests that skip unless the emulator runs).

Builds on [03-functions](../03-functions/) (a storage queue with a poison queue) and [01-managed-identity](../01-managed-identity/) (`Azure Service Bus Data Sender/Receiver` roles). Equivalents: [aws/04-sqs-and-sns](../../aws/04-sqs-and-sns/), [gcp/04-pubsub](../../gcp/04-pubsub/). Related in engineering-tutorials: [system-design/messaging/dead-letter-queues](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/dead-letter-queues), [system-design/messaging/exactly-once](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/exactly-once) and [system-design/message-queue](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/message-queue).

![The orders API sends with MessageId set to the order id and SessionId to the customer id; three queues (orders with a 30 s lock, 5 deliveries and a 10-minute duplicate window, orders-by-customer with sessions, orders-fast-lock with a 5 s lock); the consumer completes handled messages, abandons on a dependency failure and dead-letters bad messages; the dead-letter sub-queue collects MaxDeliveryCountExceeded, InvalidOrder and TTLExpiredException](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
stateDiagram-v2
  [*] --> Active: send (MessageId = order id)
  Active --> Locked: receive (peek-lock, lock 30 s)
  Locked --> [*]: complete
  Locked --> Active: abandon / lock expires (delivery_count + 1)
  Locked --> DeadLetter: dead_letter(reason)
  Active --> DeadLetter: delivered 5 times / TTL expired
  Active --> [*]: receive-and-delete (gone, even if the consumer crashes)
  DeadLetter --> [*]: inspected, fixed, re-sent
```

## The problem

The orders consumer on Service Bus lost and duplicated orders in four ways before the team understood the queue's contract:

- **Receive-and-delete** was the SDK sample's mode. A consumer that crashed after `receive` and before writing the order lost it for good: no retry, no dead letter.
- **Lock too short.** Peek-lock with a 30 s lock (the default is one minute) and a handler that sometimes takes 45 s: the lock expires, a second consumer gets the message, both process it, and the first one's `complete` fails with `MessageLockLostError`.
- **Every failure retried.** A message that is not valid JSON was abandoned 10 times (the default `MaxDeliveryCount`) before it reached the dead-letter queue: 10 x the logs, 10 x the alerts, nothing gained. A bad message should be dead-lettered on the first try with a reason.
- **Order per customer.** "Cancel" for an order was processed before "create" because two consumers took them in parallel. Sessions keep one customer's messages in order, on one receiver.
- **Retried sends.** The API retried a send after a timeout; the first send had succeeded, so two identical orders. Duplicate detection on `MessageId` drops the second within the window.

## When to use it and when not to

**Use it when**

- Work items must not be lost and are processed once each by one of several competing consumers.
- You need per-key ordering (sessions), dead-lettering with reasons, scheduled delivery, transactions across queues, or duplicate detection.
- Publish-subscribe with filters on topics, with each subscription a queue of its own.

**Do not use it when**

- Many independent readers must replay a stream from an offset: Event Hubs (Kafka protocol) or Kafka.
- Simple, cheap, very high-volume work queues without ordering or dead-letter reasons: Storage queues (lesson 03).
- Push to HTTP endpoints with event filtering across many publishers: Event Grid.

## Requirements

**Functional (the scenarios in `sbus_lesson/contract.py`)**

1. Peek-lock then complete: every message handled once, queue empty afterwards.
2. A failing dependency: abandoned 5 times, then dead-lettered by the broker with `MaxDeliveryCountExceeded`.
3. A bad message: dead-lettered at once with reason `InvalidOrder` and a description.
4. Receive-and-delete: a received message cannot be settled and is gone if the consumer dies.
5. A lock that expires: the message comes back with `delivery_count + 1`, and settling with the old lock raises `MessageLockLostError`.
6. The same `MessageId` sent twice within 10 minutes is delivered once.
7. Sessions: each customer's messages arrive in send order, interleaved sends notwithstanding.
8. A session has one receiver at a time; a second gets an error.

**Non-functional (`sbus_lesson/topology.py`, `check_config`)**

- Lock 5 s to 5 min; `MaxDeliveryCount` 1 to 10; duplicate window at least a minute; time to live longer than lock x deliveries; `orders` dead-letters expired messages.
- The emulator's `Config.json` is generated from the same topology and committed; a test keeps them equal.
- The compose file uses the pinned images and never sets `ACCEPT_EULA` itself.

## How it works

**One consumer loop** (`sbus_lesson/consumer.py`):

```python
try:
    order = parse(m)            # raises Permanent for bad messages
    handle(order)
except Permanent as e:
    receiver.dead_letter_message(m, reason="InvalidOrder", error_description=str(e)[:1024])
except Exception:
    receiver.abandon_message(m)  # the broker counts deliveries and dead-letters after 5
else:
    receiver.complete_message(m)
```

If a handler outlives the lock, the settling call raises `MessageLockLostError`. `drain` counts it (`stats.lock_lost`) and goes on: the broker delivers the message again, and one slow order must not end the consumer for all the others.

Every message is settled at most once per delivery, and the choice between retry and dead-letter is made by the kind of failure, not by counting in the consumer.

**One message per receive.** `drain` asks for one message at a time. All locks of a batch start at the receive, not when the handler reaches the message. With ten messages of 5 s each and a 30 s lock, the seventh and later ones lose their lock while they wait: another consumer gets them too, and `complete_message` fails here after the work is done. Receive more at once only if the whole batch fits into the lock, or renew the locks (`AutoLockRenewer`).

**Duplicate detection is not enough.** It drops an order that is *sent* twice. It cannot help when one message is *delivered* twice: a crash after `handle` and before `complete_message` brings the message back when the lock runs out, also inside the duplicate window. So the handler has to be idempotent in every case, for example with an upsert keyed by the order id, or with a claim in a shared store that is *in progress* or *done* as in [aws/04-sqs-and-sns](../../aws/04-sqs-and-sns/).

**Messages** carry `message_id = order id` (duplicate detection), `session_id = customer id` on the session queue, `subject` and `content_type`.

**One scenario suite, two brokers.** The scenarios take a client (`ServiceBusClient` or `MemoryBus`), a receive wait and a `sleep` function. `sbus_lesson/memory.py` implements the client surface the lesson uses (senders, peek-lock and receive-and-delete receivers, the dead-letter sub-queue, sessions, duplicate detection, time to live) with a fake clock, raising the SDK's own exception types. The unit tests run all 8 scenarios on the model in milliseconds; the integration tests run the same 8 on the emulator. A scenario that passes on the model and fails on the emulator means the model is wrong, which is the point of running both.

**The emulator** (`emulator/docker-compose.yaml`, `emulator/Config.json`). It serves one namespace, `sbemulatorns`, with the entities from `Config.json`, stores state in SQL Server, and listens for AMQP on 5672. The connection string is fixed and documented: `Endpoint=sb://localhost;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;`.

## Run it

```bash
make test                         # model scenarios; emulator scenarios skip

# Opt-in: running the emulator means accepting the emulator's licence and SQL Server's.
# Read them, then accept them yourself by setting ACCEPT_EULA:
ACCEPT_EULA=Y make servicebus-up  # prints the connection string to export
export SERVICEBUS_CONNECTION_STRING="Endpoint=sb://localhost;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;"
make integration
ACCEPT_EULA=Y make servicebus-down
```

**In CI** the `servicebus` job in `.github/workflows/azure.yml` runs only when the repository variable `RUN_SERVICEBUS_EMULATOR` is `true`. Setting that variable is the repository owner's decision to accept both licences for CI runs; nothing in this repository sets it.

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_azure_servicebus_model.py` | unit | the 8 scenarios on the in-memory model; expired messages dead-lettered with `TTLExpiredException`; duplicate detection forgets after its window; a crash between the work and `complete_message` repeats the work, also inside the window (so handlers need idempotency); eight 5-second orders under a 30-second lock are each handled once; a handler that outlives the lock does not stop the consumer; session queues need session ids and session receivers; a session waits behind its unsettled message |
| `tests/unit/test_azure_servicebus_topology.py` | unit | ISO 8601 durations; Config.json clean and equal to the topology; 5 config rules; the compose file's images and licence handling; message shape; bad bodies are `Permanent` |
| `tests/regression/test_azure_servicebus_config.py` | regression | the generated Config.json |
| `tests/integration/test_azure_servicebus_emulator.py` | integration | the 8 scenarios on the Service Bus emulator (opt-in) |

**What has not been run.** The emulator scenarios were written against azure-servicebus 7.15's documented behaviour and have not been run by the author, because running the emulator requires accepting its licence and SQL Server's; they run in the opt-in CI job. Topics with SQL filters, scheduled messages, transactions and partitioned entities are not covered (the emulator does not support all of them either).

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Consumer crash loses the message | scenario 4 | peek-lock, settle after the work |
| Handler longer than the lock | scenario 5; `test_a_handler_that_outlives_the_lock_does_not_stop_the_consumer` | lock longer than the worst case, or renew it (`AutoLockRenewer`); make handlers idempotent |
| Messages of a batch lose their lock while they wait | `test_waiting_messages_do_not_lose_their_lock` | one message per receive, or renew all locks of the batch |
| Crash after the work, before `complete_message` | `test_a_crash_before_complete_repeats_the_work`: the order is handled twice | an idempotent handler; duplicate detection does not see redeliveries |
| Bad message retried 5 to 10 times | scenario 3 | dead-letter on permanent errors, with a reason |
| Dependency outage fills the DLQ | scenario 2 | alert on DLQ length; re-send from the DLQ after the fix |
| Duplicate orders from retried sends | scenario 6 | `MessageId` = business id, duplicate detection on |
| Out-of-order processing per customer | scenarios 7 and 8 | sessions keyed by customer |
| Messages expire unseen | `test_expired_messages_are_dead_lettered_when_the_queue_says_so` | `DeadLetteringOnMessageExpiration` |

## Real-world notes

- **Settle with the SDK's helpers.** `ServiceBusReceiver` used as an iterator with `AutoLockRenewer` covers long handlers; Azure Functions' Service Bus trigger settles automatically on success and failure.
- **Dead-letter queues need an owner.** Teams alert on `DeadletteredMessages > 0`, attach a runbook that reads `dead_letter_reason`, and re-send with a tool after the fix; Service Bus Explorer in the portal can resubmit.
- **Sessions limit parallelism** to the number of active sessions: one hot customer becomes one slow lane. Choose a session key with many values.
- **Premium tier** gives predictable latency, VNet integration, larger messages (up to 100 MB) and geo-replication; Standard is shared capacity.
- **Identity, not keys.** `ServiceBusClient(fully_qualified_namespace, credential=ManagedIdentityCredential(...))` with the Data Sender/Receiver roles; `disableLocalAuth` removes connection strings from the namespace altogether.
