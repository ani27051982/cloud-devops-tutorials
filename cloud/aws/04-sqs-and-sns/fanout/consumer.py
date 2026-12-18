"""An idempotent SQS consumer: at-least-once delivery in, exactly-once effects out.

Author: Animesh Kumar Dubey

SQS standard queues deliver every message at least once: a consumer that crashes after
its side effect and before ``DeleteMessage`` gets the message again when the visibility
timeout ends, and SNS itself may deliver twice. So the consumer:

1. **claims** the event id in an idempotency store (a conditional write: only one claim
   succeeds while it is in progress, a completed id is never processed again);
2. runs the handler;
3. marks the id **done**, then deletes the message (a crash between 3 and the delete
   only causes a duplicate that step 1 skips);
4. on failure releases the claim and sets the message's visibility to a backoff
   (5 s, 10 s, 20 s ...), so retries spread out; after ``maxReceiveCount`` receives
   SQS moves it to the dead-letter queue by itself.

The store is a protocol: ``MemoryStore`` here, ``DynamoStore`` (lesson 05's conditional
write) in production. A claim has a lease, so a consumer that dies mid-handler does not
block the event forever.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol


class Store(Protocol):
    def claim(self, key: str, lease_s: float) -> bool: ...
    def done(self, key: str) -> None: ...
    def release(self, key: str) -> None: ...


@dataclass
class MemoryStore:
    clock: Callable[[], float] = time.monotonic
    state: dict[str, tuple[str, float]] = field(default_factory=dict)

    def claim(self, key: str, lease_s: float) -> bool:
        cur = self.state.get(key)
        if cur and (cur[0] == "DONE" or cur[1] > self.clock()):
            return False
        self.state[key] = ("IN_PROGRESS", self.clock() + lease_s)
        return True

    def done(self, key: str) -> None:
        self.state[key] = ("DONE", float("inf"))

    def release(self, key: str) -> None:
        self.state.pop(key, None)


class DynamoStore:
    """The same protocol on a DynamoDB table with a string hash key ``pk`` (see lesson 05)."""

    def __init__(self, client, table: str, clock: Callable[[], float] = time.time) -> None:
        self.client, self.table, self.clock = client, table, clock

    def claim(self, key: str, lease_s: float) -> bool:
        now = self.clock()
        try:
            self.client.put_item(
                TableName=self.table,
                Item={"pk": {"S": f"EVENT#{key}"}, "status": {"S": "IN_PROGRESS"},
                      "lease_until": {"N": str(now + lease_s)}, "expires_at": {"N": str(int(now) + 7 * 86400)}},
                ConditionExpression="attribute_not_exists(pk) OR (#s = :p AND lease_until < :now)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":p": {"S": "IN_PROGRESS"}, ":now": {"N": str(now)}})
            return True
        except self.client.exceptions.ConditionalCheckFailedException:
            return False

    def done(self, key: str) -> None:
        self.client.update_item(TableName=self.table, Key={"pk": {"S": f"EVENT#{key}"}},
                                UpdateExpression="SET #s = :d", ExpressionAttributeNames={"#s": "status"},
                                ExpressionAttributeValues={":d": {"S": "DONE"}})

    def release(self, key: str) -> None:
        self.client.delete_item(TableName=self.table, Key={"pk": {"S": f"EVENT#{key}"}})


def event_of(message: dict) -> dict:
    """The order event from an SQS message: raw delivery body, or inside the SNS envelope."""
    body = json.loads(message["Body"])
    if isinstance(body, dict) and body.get("Type") == "Notification" and "Message" in body:
        return json.loads(body["Message"])
    return body


@dataclass
class Stats:
    processed: int = 0
    duplicates: int = 0
    failed: int = 0


@dataclass
class Consumer:
    sqs: object
    queue_url: str
    handler: Callable[[dict], None]
    store: Store
    visibility_s: int = 30
    backoff_base_s: int = 5
    stats: Stats = field(default_factory=Stats)

    def poll(self, wait_s: int = 1, max_messages: int = 10) -> int:
        resp = self.sqs.receive_message(QueueUrl=self.queue_url, MaxNumberOfMessages=max_messages,
                                        WaitTimeSeconds=wait_s, MessageSystemAttributeNames=["ApproximateReceiveCount"])
        messages = resp.get("Messages", [])
        for m in messages:
            self._one(m)
        return len(messages)

    def _one(self, m: dict) -> None:
        event = event_of(m)
        key = event["eventId"]
        if not self.store.claim(key, lease_s=self.visibility_s):
            # done before, or another copy is in progress: that copy stays in the queue until
            # it succeeds or reaches the DLQ, so this copy can go
            self.stats.duplicates += 1
            self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"])
            return
        try:
            self.handler(event)
        except Exception:
            self.store.release(key)
            self.stats.failed += 1
            receives = int(m.get("Attributes", {}).get("ApproximateReceiveCount", "1"))
            delay = min(self.backoff_base_s * 2 ** (receives - 1), 43200)
            self.sqs.change_message_visibility(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"],
                                               VisibilityTimeout=delay)
            return
        self.store.done(key)
        self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"])
        self.stats.processed += 1
