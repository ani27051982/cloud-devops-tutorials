# Pub/Sub: ordering keys, filters, ack deadlines and dead-letter topics for order events

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp--cloud-gcp-04-pubsub.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

Author: Animesh Kumar Dubey

> Python 3.13, google-cloud-pubsub 2.44.1, the Pub/Sub emulator from `gcr.io/google.com/cloudsdktool/google-cloud-cli:596.0.1-emulators` in Docker, pytest 9.2.0. No Google Cloud project. `make test` from inside this folder (39 unit and regression tests, 8 integration tests, about 70 seconds: three tests wait out a 10-second ack deadline on purpose).

Builds on [03-cloud-functions](../03-cloud-functions/) (which publishes `order.created`). Equivalents: [aws/04-sqs-and-sns](../../aws/04-sqs-and-sns/), [azure/04-service-bus](../../azure/04-service-bus/). Related in engineering-tutorials: [system-design/messaging/dead-letter-queues](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/dead-letter-queues), [system-design/messaging/exactly-once](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/exactly-once) and [system-design/message-queue](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/message-queue).

![create_order publishes to the order-created topic with ordering_key set to the customer id and attributes type and orderId. The order-created-worker subscription filters on type = order.created, has a 30 s ack deadline, ordering on and a 10 to 600 s retry backoff; the worker acks after work, nacks on failure and extends the lease while busy. After 5 delivery attempts a message moves to the order-created-dlq topic, read by a dlq-inspect subscription that is alerted on and replayed after a fix](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  P["publisher<br/>ordering_key = customerId"] --> T[(order-created)]
  T --> S["order-created-worker<br/>filter, ack 30 s, ordering, backoff 10-600 s"]
  S -- pull --> W[worker]
  W -- "ack after work" --> S
  W -. "nack (deadline 0) on failure" .-> S
  W -. "modifyAckDeadline while busy" .-> S
  S -- "5th failed delivery" --> D[(order-created-dlq)]
  D --> I["order-created-dlq-inspect"]
```

## The problem

The first subscription (`config/first-draft.yaml`) was created with `gcloud pubsub subscriptions create` and defaults, and hit 8 checks:

- **Ack deadline 10 s** with handlers that take up to 12 s at p99: slow messages were redelivered while still in work, and two workers processed the same order.
- **No retry policy.** A nack came straight back, hundreds of times a second, while the inventory service was down.
- **maxDeliveryAttempts 200** (the API refuses it; 100 is the limit) and **nobody subscribed to the dead-letter topic**, so dead-lettered messages would have been dropped. The Pub/Sub service agent had no permission to dead-letter at all.
- **1 hour retention** and the default **31-day expiry** for an idle subscription.
- A filter written as `==`, which the filter language does not have.

## When to use it and when not to

**Use it when**

- Producers and consumers scale and fail independently, and every consumer group gets its own copy (one subscription each).
- You want push to an HTTPS endpoint or Eventarc, pull for batch workers, or delivery straight into BigQuery or Cloud Storage.
- Per-key order (one customer's events) is enough; global order is not needed.

**Do not use it when**

- Consumers must replay from an offset or read a partition in strict order at very high throughput: Google Cloud Managed Service for Apache Kafka ([engineering-tutorials: kafka-partitions-consumer-groups](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/kafka-partitions-consumer-groups)).
- You need request/response or delayed scheduling per message: Cloud Tasks.
- A database write and its event must commit together: a transactional outbox first ([05-firestore](../05-firestore/)).

## Requirements

**Functional**

- Only `order.created` reaches the worker; one customer's events arrive in publish order.
- A failing message is retried with backoff and, after 5 attempts, kept on a dead-letter topic for inspection.
- A repeated delivery of an order the worker has finished is acknowledged without processing it again; work longer than the ack deadline is not redelivered.
- No order is lost when a worker dies: the message is acknowledged only after the work.

**Non-functional (`pubsub_lesson/topology.py`)**

- Ack deadline at least 2x the p99 handler time; retry backoff 10 to 600 s; 5 to 100 delivery attempts; a subscription on every dead-letter topic and the service agent's two grants.
- 7-day retention; subscriptions that never expire; valid filter syntax.

## How it works

**Topology as data** (`config/pubsub.yaml`). Checked by `check()`, turned into `CreateSubscription` requests by `subscription_request()`, and created by `apply()` on the emulator in the tests or on a project with the same code.

**The worker** (`pubsub_lesson/worker.py`):

```python
self.handle(json.loads(msg.data))                       # may take longer than the deadline...
self.sub.modify_ack_deadline(..., ack_deadline_seconds=self.ack_deadline)  # ...so a thread extends the lease
self.seen.add(order_id)                                  # the work is done: remember that first...
self.sub.acknowledge(..., ack_ids=[received.ack_id])     # ...then acknowledge
self.sub.modify_ack_deadline(..., ack_deadline_seconds=0)  # on failure: nack, retry policy applies
```

A delivery whose `orderId` was already processed is acknowledged and skipped: Pub/Sub delivers at least once, and a publisher retry can publish twice. The order of the last two steps matters. If the ack fails, the message comes back; because the worker has already remembered the order, it only repeats the ack, not the work.

**One message per pull.** `drain` pulls one message at a time. The ack deadline of every message in a batch starts at the pull, and the worker extends only the lease of the one it is working on. With ten messages of 12 s each and a 30 s deadline, the third and later ones would expire while they wait, and another worker would get them too. Pull more at once only if the whole batch fits into the deadline, or extend the lease of the waiting messages as well (the streaming pull client does).

**What `seen` does not cover.** It is the memory of one worker. Two workers that hold copies of the same order at the same time both process it, and so does the next worker after a crash between the work and `seen.add`. With several workers the memory belongs in a shared store such as Firestore ([05-firestore](../05-firestore/)), and there one create-only write per order id is not enough:

- Written *before* the work, it loses orders. If the worker dies in the middle, the redelivered message finds the id, looks like a duplicate and is acknowledged, and nobody has done the work.
- Written *after* the work, it loses nothing, but two workers still run the order at the same time.

The safe form is a claim with two states: *in progress* with a lease that runs out, and *done*. Only a done order may be acknowledged; one in progress goes back to the queue until the lease ends. [aws/04-sqs-and-sns](../../aws/04-sqs-and-sns/) builds it (`fanout/consumer.py`). A crash after the side effect and before the done mark still repeats the work, so make the side effect itself idempotent, for example with the order id as the payment provider's idempotency key.

**Ordering keys.** With `enable_message_ordering` on the subscription and on the publisher, messages with the same key are delivered in publish order; different keys are independent, so a slow customer does not hold up the others.

**Dead-lettering.** After `maxDeliveryAttempts` failed deliveries, Pub/Sub publishes the message to the dead-letter topic (on a best-effort basis: the service may count a few more or fewer than the emulator's exact 5) with attributes such as `CloudPubSubDeadLetterSourceDeliveryCount`. `delivery_attempt` on each received message counts up only on subscriptions with a dead-letter policy.

## Run it

```bash
make check                    # lesson config: no problems
make check FILE=first-draft   # 8 findings
make requests
make pubsub-up                # optional: an emulator on :8085
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_gcp_pubsub_topology.py` | unit | the lesson topology is clean; the first draft's 8 findings; each of 10 rules fires on its own breakage; 16 filter expressions; durations; the requests carry every setting, topic retention too |
| `tests/unit/test_gcp_pubsub_worker.py` | unit | ack once and remember; a failed ack does not run the order again; a worker killed in the handler has settled and remembered nothing; nack and forget on failure; the lease is extended during long work and nothing is sent after the ack; a batch with a duplicate and delivery attempts |
| `tests/regression/test_gcp_pubsub_requests.py` | regression | the CreateSubscription requests; the first draft's findings |
| `tests/integration/test_gcp_pubsub_emulator.py` | integration | in the emulator: the topology as configured; the filter drops `order.cancelled`; 3 customers x 5 events arrive in order per customer; a poison message reaches the dead-letter topic after exactly 5 deliveries; a duplicate publish is processed once; two workers and two 7-second orders with a 10-second deadline: each order runs once; an unacked message returns after the ack deadline with attempt 2; lease extension keeps a 13-second job from being redelivered |

**What the emulator does not do.** IAM (the service agent's grants are only checked statically), exactly-once delivery, authenticated push and BigQuery subscriptions, and the service's quotas and throughput limits. It also does not keep ordering on *redelivery* of a nacked batch, which the service does; the ordering test acknowledges every message on first delivery.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Same order processed by two workers | `test_unacked_message_comes_back_after_the_ack_deadline` | ack deadline >= 2x p99, lease extension (`test_lease_extension_...`) |
| Messages of a batch expire while they wait | `test_a_busy_worker_does_not_hold_messages_it_has_not_started` | one message per pull, or extend the whole batch |
| Ack fails after the work | `test_a_failed_ack_does_not_run_the_order_again` | remember the order before the ack |
| Worker dies in the handler | `test_a_worker_killed_in_the_handler_has_not_remembered_the_order` | acknowledge and remember only after the work |
| Two copies of one order in two workers at once, or a crash between the work and `seen.add` | not hidden here: the order runs twice | a shared claim (in progress with a lease, done) and an idempotent side effect |
| Retry storm on a dependency outage | PS007 | retry policy with exponential backoff |
| Poison message blocks or loops | `test_poison_message_goes_to_the_dead_letter_topic_after_5_attempts` | dead-letter policy, 5 attempts |
| Dead-lettered messages vanish | PS004, PS005 | a subscription on the DLQ topic; grant the service agent |
| Duplicate side effects | `test_redelivered_duplicate_is_processed_once` | idempotent consumer keyed by order id |
| Out-of-order updates for one customer | `test_ordering_keys_keep_each_customers_order` | ordering keys, ordering on the subscription |
| Orders lost after an outage | PS009 | 7-day retention; seek to a snapshot to replay |
| Subscription silently deleted | PS008 | `expirationPolicy.ttl: ""` |

## Real-world notes

- **Streaming pull** (`subscriber.subscribe(path, callback)`) is what long-running workers use; it manages leases and flow control (`max_messages`, `max_bytes`) for you. Unary pull, as here, suits jobs and makes each step visible.
- **Replay.** Create a snapshot before a risky deploy; `seek` to it replays everything acknowledged since. Replaying from the DLQ is a small job that republishes to the main topic after the fix.
- **Exactly-once delivery** (a subscription setting) removes redelivery after a successful ack within a region, but the handler's side effects still need idempotency across retries.
- **Monitoring.** Alert on `subscription/oldest_unacked_message_age` and on the DLQ subscription's `num_undelivered_messages`, not only on errors.
