# SQS and SNS: fan-out with filters, dead-letter queues and a consumer that survives duplicates

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws--cloud-aws-04-sqs-and-sns.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)

Author: Animesh Kumar Dubey

> Python 3.13, boto3 1.45.3, Moto 5.2.7 in Docker, pytest 9.2.0. No AWS account. `make test` from inside this folder (55 unit and regression tests, 8 integration tests).

Builds on [03-lambda-and-api-gateway](../03-lambda-and-api-gateway/) (the orders API that publishes the events) and [01-iam-least-privilege](../01-iam-least-privilege/) (the queue policies are IAM documents). Equivalents: [azure/04-service-bus](../../azure/04-service-bus/), [gcp/04-pubsub](../../gcp/04-pubsub/). Related in engineering-tutorials: [system-design/messaging/dead-letter-queues](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/dead-letter-queues), [system-design/messaging/exactly-once](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/exactly-once) and [system-design/patterns/retry-backoff](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/retry-backoff).

![The orders service publishes to the orders-events topic; SNS delivers to billing (all events), shipping (created orders with quantity above 0, not test traffic) and audit (with the SNS envelope); an idempotent consumer polls each queue and poison messages land in a per-queue DLQ](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  O[orders service] -- Publish + attributes --> T((SNS orders-events))
  T -- all, raw --> B[SQS billing]
  T -- "type=order.created, quantity>0, channel!=test" --> S[SQS shipping]
  T -- all, envelope --> A[SQS audit]
  B -- long poll 20 s --> C[idempotent consumer]
  C -- "claim eventId, handle, done, delete" --> K[(DynamoDB processed)]
  B -. "3 receives" .-> BD[billing-dlq 14 days]
  S -- long poll 20 s --> C
  A -- long poll 20 s --> C
  S -. "5 receives" .-> SD[shipping-dlq]
  A -. "10 receives" .-> AD[audit-dlq]
```

## The problem

Without a broker, the orders API calls billing, shipping and audit itself. One slow service makes every order slow; one down service fails every order. With one queue per consumer behind one topic, the API publishes once and returns. Then the new problems:

- **At-least-once delivery.** A standard SQS queue can deliver a message twice, and a consumer that crashes after charging the card but before `DeleteMessage` gets it again after the visibility timeout. Without idempotency, that is a double charge.
- **Visibility timeout too short.** A 30 s timeout with a handler that sometimes takes 40 s: the message reappears while still being processed and a second consumer runs it in parallel.
- **Poison messages.** One malformed event fails every time. Without a redrive policy it is retried until the retention period ends (4 days by default), blocking nothing in a standard queue but costing a receive every 30 s, about 11,500 receives, and hiding real failures in the noise.
- **DLQ that expires too early.** A message keeps its original enqueue timestamp when moved to a standard DLQ. A 4-day source queue into a 4-day DLQ: a message that failed for 3 days 23 hours expires an hour after it lands.
- **Filtering in code.** Shipping receives every event and drops 90% of them: you pay for the deliveries, the receives and the deletes.

## When to use it and when not to

**Use it when**

- One event has several independent consumers that must not slow each other down (fan-out).
- Consumers can be idempotent, and order across messages does not matter (or a FIFO queue with message groups is enough).
- You want the broker managed: no partitions, no brokers to patch, pay per request.

**Do not use it when**

- Consumers need to replay history or read from an offset (a log: Kinesis, Kafka/MSK).
- You need strict global order at high throughput (FIFO queues give order per message group, with throughput limits).
- The caller needs the result now: that is a request, not an event; keep it synchronous.
- Messages are larger than 1 MiB, the limit of both services: store the payload in S3 and send a pointer. An SNS topic accepts only 256 KiB until you raise its `MaximumMessageSize` attribute (since September 2026).

## Requirements

**Functional**

- One publish reaches billing and audit always, and shipping only for `order.created` with `quantity > 0` and `channel` not `test` (`fanout/topology.py`, the routing golden).
- Billing and shipping get the raw message body; audit gets the SNS envelope (message id, topic ARN, timestamp) as evidence.
- Each event is handled once per queue even when delivered twice, after a crash between marking it done and the delete, and with two consumers on one queue.
- No event is lost when a consumer dies in the middle of its handler: the message stays in the queue until some consumer has finished it, or it reaches the DLQ.
- Failures retry with exponential backoff (5, 10, 20 s ... capped at 12 h) and move to the DLQ after `maxReceiveCount`.

**Non-functional**

- Visibility timeout = 6 x the worst processing time (billing 30 s, shipping 60 s, audit 12 s), and at most 5 messages per receive.
- Long polling 20 s everywhere; SQS-managed encryption on every queue.
- DLQ retention 14 days > source retention 4 days; each DLQ's `RedriveAllowPolicy` names only its own source queue.
- Each queue's policy admits only `sns.amazonaws.com` with `aws:SourceArn` equal to the topic.
- Filter policies stay within SNS's limits (5 keys, 150 value combinations; `filter_policy.combinations`).

## How it works

**The topology as data** (`fanout/topology.py`):

```python
"shipping": {"filter": {"type": ["order.created"], "quantity": [{"numeric": [">", 0]}],
                        "channel": [{"anything-but": ["test"]}]},
             "raw": True, "max_receive": 5, "processing_s": 10, "retention_days": 4},
```

`create()` builds DLQs first (a redrive policy needs the DLQ's ARN), then the queues with `RedrivePolicy`, the queue policy, the DLQ's redrive-allow policy and the subscription with `FilterPolicyScope: MessageAttributes`. `publish()` sends `type`, `channel` (String) and `quantity` (Number) as message attributes, because filters on attributes do not need SNS to parse the body.

**Filter semantics** (`fanout/filter_policy.py`). A policy matches when **every key** matches **any of its values**; a missing attribute fails the key (except `exists: false`). `numeric`, `anything-but`, `prefix` and `exists` are implemented, the same rules SNS applies; the unit tests and the routing golden pin them, and the integration test checks Moto agrees for the lesson's events.

**The consumer** (`fanout/consumer.py`). For each message:

```python
claim = self.store.claim(key, owner, lease_s=self.visibility_s)
if claim.state == DONE:    # handled before: a duplicate
    ...delete_message
elif claim.state == BUSY:  # another worker holds the claim, or died holding it
    ...change_message_visibility(claim.retry_in_s)     # look again when its lease is over
else:
    handle(event)          # side effect
    self.store.done(key)   # record success
    sqs.delete_message(...)  # only now
# on exception: store.release(key, owner); change_message_visibility(backoff)
```

**Busy is not done.** The two answers look alike (the claim failed) and need opposite actions. A done event is finished, so its copy can be deleted. A busy event is finished only if its worker survives. When a worker dies in the middle, its message returns after the visibility timeout, and the dead worker's claim can still be running at that moment: the lease starts at the claim, a little after the message was received, and much later for the last message of a batch. Deleting the message there would lose the event for good. So the consumer hides it for the rest of the lease and looks again. That costs one receive out of `maxReceiveCount`.

`DynamoStore.claim` is one conditional `PutItem`: `attribute_not_exists(pk) OR (#s = :p AND lease_until < :now)`. When it fails, `ReturnValuesOnConditionCheckFailure="ALL_OLD"` hands back the item that was in the way, so the same call tells done from busy and how long the lease still runs. A claim has a lease equal to the visibility timeout, so a consumer that dies mid-handler does not block the event forever. It also has an owner: `release` deletes the claim only if it still belongs to the caller, so a slow consumer that outlived its lease cannot reopen an event that another one has taken over or finished. The key is the event's own `eventId`, not the SQS message id, because a duplicate publish produces a new message id for the same event.

**A batch shares one clock.** The visibility timeout of all messages in a batch starts at the receive, but this consumer handles them one after another. With ten messages of 5 s each, the seventh would start after 30 s, when it is already visible again: another consumer takes it, and each such round costs one of its three receives, until a message that nobody ever tried lands in the DLQ. So `poll` asks for 5 messages: even at the worst case the last one ends at 5 x, inside the 6 x of the timeout. To take ten, handle them in parallel, or extend the timeout of the ones that wait.

**Backoff without a scheduler.** On failure, the consumer sets the message's visibility to `5 * 2 ** (receives - 1)` seconds, using `ApproximateReceiveCount`. The message comes back later by itself; after `maxReceiveCount` receives SQS moves it to the DLQ. A body that is not JSON, or has no `eventId` in text form, goes the same way: it must not end the loop, or one bad message would stop the queue for all the others.

## Run it

```bash
make moto-up            # Moto on :5000, optional: the tests start their own container
make test               # unit + regression + integration
make moto-down
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_aws_fanout_topology.py` | unit | shipping gets only real created orders; filter operators; policies inside SNS limits; visibility = 6 x processing; DLQ outlives its source; redrive policy and queue policy contents |
| `tests/unit/test_aws_fanout_consumer.py` | unit | with an in-memory SQS (`fake_sqs.py`): once-only handling, duplicates skipped, a crash after marking done is safe, a worker killed mid-handler loses nothing, a copy of an event in progress waits in the queue, a late release leaves the next worker's claim alone, backoff 5, 10, 20 s then DLQ after 3 receives, a malformed message goes to the DLQ without stopping the others, a batch ends before its last message is visible again, a failure after the visibility timeout does not stop the consumer, a failed claim is released, an expired lease is taken over, envelope and raw give the same event |
| `tests/regression/test_aws_fanout_routing.py` | regression | which queues get each of 5 events; the exact queue attributes |
| `tests/integration/test_aws_fanout_moto.py` | integration | in Moto: the topology reads back; fan-out and filters; raw vs envelope; a received message is invisible for the timeout; a poison message reaches the DLQ after 3 receives; the DynamoDB claim store; an event survives a worker that dies in the middle; two consumers on one queue process 20 events exactly once |

**What Moto does not show.** Real SQS delivers duplicates rarely and unpredictably; the unit tests force them with the fake. Moto does not enforce the queue policy on SNS deliveries, so the policy is checked as a document.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Handler slower than the visibility timeout | `test_visibility_timeout_hides_a_received_message`; the 6x rule in the topology test; `test_a_batch_is_finished_before_its_last_message_is_visible_again` | 6x the worst case and batches of 5, or extend with `ChangeMessageVisibility` while working |
| Crash between marking done and delete | `test_crash_after_side_effect_before_delete_is_safe` | idempotency store keyed by event id, delete last |
| Crash in the middle of the handler | `test_a_worker_killed_mid_handler_does_not_lose_the_event`, `test_an_event_survives_a_worker_that_dies_in_the_middle` | delete a message only when its event is done; leave a busy one in the queue until the lease ends |
| Crash between the side effect and marking done | not hidden here: the event runs again when the lease ends | make the side effect itself idempotent (the event id as the payment provider's idempotency key), or write it in one transaction with the done mark |
| Poison message retried for days | `test_poison_message_moves_to_the_dlq_after_max_receive_count` | redrive policy with a small `maxReceiveCount` |
| DLQ expires messages early | `test_dlq_outlives_its_source_queue` | DLQ retention 14 days, longer than the source |
| Any SNS topic in any account can fill the queue | `test_queue_policy_admits_only_the_topic` | `ArnEquals aws:SourceArn` |
| Filter combinations over the SNS limit | `test_policies_stay_inside_the_sns_limits` | fewer keys or values; route by `type` and filter in a second step |
| Nobody looks at the DLQ | not testable here | alarm on `ApproximateNumberOfMessagesVisible > 0` for every DLQ, and redrive with `StartMessageMoveTask` after the fix |

## Real-world notes

- **Lambda as the consumer** replaces the polling loop: the event source mapping long-polls, batches up to 10 (or more with a batching window) and deletes on success. Return `batchItemFailures` so one bad message does not retry the whole batch.
- **FIFO topics and queues** give order per `MessageGroupId` and five-minute deduplication; the consumer still needs to be idempotent beyond five minutes.
- **EventBridge** is the alternative to SNS when you need more targets than queues and functions, archive and replay, schema discovery, or cross-account buses; it costs more per event and adds latency. Routing on the body alone is no reason to change: SNS filters on JSON properties too, with `FilterPolicyScope: MessageBody`.
- **Large payloads**: store in S3 and publish a pointer (the "claim check" pattern); the extended client libraries do this automatically.
- **Count the cost of polling.** An idle queue with 20 s long polling costs about 130,000 requests a month per consumer, well under a dollar; short polling ten times a second costs 200 times more.
