"""A pull worker for order.created: ack on success, nack on failure, skip duplicates, extend long work.

Author: Animesh Kumar Dubey

Works with google.cloud.pubsub_v1.SubscriberClient (unary pull, as Cloud Run jobs and
batch workers use it) or anything with the same pull / acknowledge /
modify_ack_deadline methods.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Stats:
    processed: list[str] = field(default_factory=list)
    duplicates: int = 0
    nacked: int = 0
    attempts: dict[str, int] = field(default_factory=dict)


class Worker:
    def __init__(self, subscriber, subscription: str, handle: Callable[[dict], None], *, seen: set[str] | None = None,
                 ack_deadline: int = 30):
        self.sub, self.path, self.handle = subscriber, subscription, handle
        self.seen = seen if seen is not None else set()  # this worker's memory only; the README has the shared form
        self.ack_deadline = ack_deadline
        self.stats = Stats()

    def _extend(self, ack_id: str, stop: threading.Event) -> None:
        """Lease management: push the deadline out while the handler is still working."""
        while not stop.wait(self.ack_deadline / 2):
            self.sub.modify_ack_deadline(subscription=self.path, ack_ids=[ack_id], ack_deadline_seconds=self.ack_deadline)

    def process(self, received) -> str:
        msg = received.message
        order_id = msg.attributes.get("orderId") or msg.message_id
        self.stats.attempts[order_id] = max(self.stats.attempts.get(order_id, 0), received.delivery_attempt or 1)
        if order_id in self.seen:
            self.sub.acknowledge(subscription=self.path, ack_ids=[received.ack_id])
            self.stats.duplicates += 1
            return "duplicate"
        stop = threading.Event()
        lease = threading.Thread(target=self._extend, args=(received.ack_id, stop), daemon=True)
        lease.start()
        try:
            self.handle(json.loads(msg.data))
            failed = False
        except Exception:  # noqa: BLE001 - any failure: let Pub/Sub retry, then dead-letter
            failed = True
        finally:
            stop.set()
            lease.join()  # no extension can land after the ack or nack below
        if failed:
            self.sub.modify_ack_deadline(subscription=self.path, ack_ids=[received.ack_id], ack_deadline_seconds=0)
            self.stats.nacked += 1
            return "nacked"
        self.seen.add(order_id)  # after the work and before the ack: if the ack fails, the copy that comes back is skipped
        self.stats.processed.append(order_id)
        self.sub.acknowledge(subscription=self.path, ack_ids=[received.ack_id])
        return "acked"

    def drain(self, max_messages: int = 1, timeout: float = 10) -> int:
        """Pull once and process everything returned; the number of messages seen.

        One message at a time by default: every deadline of a batch starts at the pull, and only the
        message in work has its lease extended, so the others would expire while they wait.
        """
        got = self.sub.pull(subscription=self.path, max_messages=max_messages, timeout=timeout).received_messages
        for r in got:
            self.process(r)
        return len(got)
