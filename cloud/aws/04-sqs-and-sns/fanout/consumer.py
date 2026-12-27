"""An idempotent SQS consumer: at-least-once delivery in, exactly-once effects out.

Author: Animesh Kumar Dubey

SQS standard queues deliver every message at least once: a consumer that crashes after
its side effect and before ``DeleteMessage`` gets the message again when the visibility
timeout ends, and SNS itself may deliver twice. So the consumer:

1. **claims** the event id in an idempotency store (a conditional write) and gets one of
   three answers: the claim is *mine*, the event is *done*, or another worker is *busy*
   with it. A done event is a duplicate: delete the message. A busy one is not: that
   worker may be dead, and then this message is the only copy left. It stays in the queue
   and comes back when the claim's lease has run out;
2. runs the handler;
3. marks the id **done**, then deletes the message (a crash between 3 and the delete
   only causes a duplicate that step 1 skips);
4. on failure releases the claim and sets the message's visibility to a backoff
   (5 s, 10 s, 20 s ...), so retries spread out; after ``maxReceiveCount`` receives
   SQS moves it to the dead-letter queue by itself. Waiting for a busy event costs one
   receive too. A message that is no event at all takes the same way.

The store is a protocol: ``MemoryStore`` here, ``DynamoStore`` (lesson 05's conditional
write) in production. A claim has a lease, so a consumer that dies mid-handler does not
block the event forever, and an owner, so a consumer that outlives its lease cannot
release the claim of the one that took over.
"""

from __future__ import annotations

import json
import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Protocol


MINE, BUSY, DONE = "MINE", "BUSY", "DONE"
BATCH = 5  # handled one after another inside a visibility timeout of 6 x the worst processing time


@dataclass(frozen=True)
class Claim:
    state: str
    retry_in_s: float = 0  # BUSY only: how long the other worker's lease still runs

    @property
    def mine(self) -> bool:
        return self.state == MINE


class Store(Protocol):
    def claim(self, key: str, owner: str, lease_s: float) -> Claim: ...
    def done(self, key: str) -> None: ...
    def release(self, key: str, owner: str) -> None: ...


@dataclass
class MemoryStore:
    clock: Callable[[], float] = time.monotonic
    state: dict[str, tuple[str, float, str]] = field(default_factory=dict)  # status, lease end, owner

    def claim(self, key: str, owner: str, lease_s: float) -> Claim:
        status, lease_until, _ = self.state.get(key, ("NEW", 0.0, ""))
        now = self.clock()
        if status == "DONE":
            return Claim(DONE)
        if status == "IN_PROGRESS" and lease_until > now:
            return Claim(BUSY, lease_until - now)
        self.state[key] = ("IN_PROGRESS", now + lease_s, owner)
        return Claim(MINE)

    def done(self, key: str) -> None:
        self.state[key] = ("DONE", float("inf"), "")

    def release(self, key: str, owner: str) -> None:
        status, _, holder = self.state.get(key, ("NEW", 0.0, ""))
        if status == "IN_PROGRESS" and holder == owner:
            del self.state[key]


class DynamoStore:
    """The same protocol on a DynamoDB table with a string hash key ``pk`` (see lesson 05)."""

    def __init__(self, client, table: str, clock: Callable[[], float] = time.time) -> None:
        self.client, self.table, self.clock = client, table, clock

    def claim(self, key: str, owner: str, lease_s: float) -> Claim:
        now = self.clock()
        try:
            self.client.put_item(
                TableName=self.table,
                Item={"pk": {"S": f"EVENT#{key}"}, "status": {"S": "IN_PROGRESS"}, "owner": {"S": owner},
                      "lease_until": {"N": str(now + lease_s)}, "expires_at": {"N": str(int(now) + 7 * 86400)}},
                ConditionExpression="attribute_not_exists(pk) OR (#s = :p AND lease_until < :now)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":p": {"S": "IN_PROGRESS"}, ":now": {"N": str(now)}},
                ReturnValuesOnConditionCheckFailure="ALL_OLD")  # why it failed, without a second read
            return Claim(MINE)
        except self.client.exceptions.ConditionalCheckFailedException as e:
            held = e.response["Item"]
            if held["status"]["S"] == "DONE":
                return Claim(DONE)
            return Claim(BUSY, max(0.0, float(held["lease_until"]["N"]) - now))

    def done(self, key: str) -> None:
        self.client.update_item(TableName=self.table, Key={"pk": {"S": f"EVENT#{key}"}},
                                UpdateExpression="SET #s = :d", ExpressionAttributeNames={"#s": "status"},
                                ExpressionAttributeValues={":d": {"S": "DONE"}})

    def release(self, key: str, owner: str) -> None:
        try:
            self.client.delete_item(TableName=self.table, Key={"pk": {"S": f"EVENT#{key}"}},
                                    ConditionExpression="#s = :p AND #o = :me",
                                    ExpressionAttributeNames={"#s": "status", "#o": "owner"},
                                    ExpressionAttributeValues={":p": {"S": "IN_PROGRESS"}, ":me": {"S": owner}})
        except self.client.exceptions.ConditionalCheckFailedException:
            pass  # the lease ran out and another worker took over, or finished the event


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
    busy: int = 0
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

    def poll(self, wait_s: int = 1, max_messages: int = BATCH) -> int:
        resp = self.sqs.receive_message(QueueUrl=self.queue_url, MaxNumberOfMessages=max_messages,
                                        WaitTimeSeconds=wait_s, MessageSystemAttributeNames=["ApproximateReceiveCount"])
        messages = resp.get("Messages", [])
        for m in messages:
            self._one(m)
        return len(messages)

    def _one(self, m: dict) -> None:
        try:
            event = event_of(m)
            key = event["eventId"]
            if not isinstance(key, str):
                raise TypeError("eventId must be a string")
        except (ValueError, KeyError, TypeError):  # not JSON, or no event: only the DLQ can take it
            self._failed(m)
            return
        owner = uuid.uuid4().hex
        claim = self.store.claim(key, owner, lease_s=self.visibility_s)
        if claim.state == DONE:  # handled before: this copy can go
            self.stats.duplicates += 1
            self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"])
            return
        if claim.state == BUSY:  # another worker has it, or died with it: look again when the lease is over
            self.stats.busy += 1
            self._retry_in(m, claim.retry_in_s)
            return
        try:
            self.handler(event)
        except Exception:
            self.store.release(key, owner)
            self._failed(m)
            return
        self.store.done(key)
        self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"])
        self.stats.processed += 1

    def _failed(self, m: dict) -> None:
        self.stats.failed += 1
        receives = int(m.get("Attributes", {}).get("ApproximateReceiveCount", "1"))
        self._retry_in(m, self.backoff_base_s * 2 ** (receives - 1))

    def _retry_in(self, m: dict, seconds: float) -> None:
        """Hide the message for this long (whole seconds, SQS allows at most 12 hours)."""
        try:
            self.sqs.change_message_visibility(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"],
                                               VisibilityTimeout=min(max(1, math.ceil(seconds)), 43200))
        except self.sqs.exceptions.MessageNotInflight:
            pass  # its visibility timeout is over: it is in the queue again already
