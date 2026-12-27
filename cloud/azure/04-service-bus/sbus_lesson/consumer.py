"""Sending orders and draining a queue with peek-lock settlement.

Author: Animesh Kumar Dubey

Each received message is settled exactly once:

* handled -> ``complete_message`` (removed);
* ``Permanent`` error (the message itself is wrong) -> ``dead_letter_message`` now, with a
  reason, because retrying cannot help;
* any other error (a dependency is down) -> ``abandon_message``: it comes back with
  delivery_count + 1, and the broker dead-letters it after MaxDeliveryCount.

A handler that outlives the lock cannot settle any more (``MessageLockLostError``). That
message comes back by itself, so it is counted and the loop goes on.

The order id is the MessageId, so the queue's duplicate detection drops an order that is
*sent* twice within its window. It does nothing about a message that is *delivered* twice: a
crash after ``handle`` and before ``complete_message``, or a lock that runs out, brings the
same message back, so the handler always has to be idempotent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from azure.servicebus import ServiceBusMessage
from azure.servicebus.exceptions import MessageLockLostError


class Permanent(Exception):
    """The message can never be processed (bad schema, unknown customer)."""


def order_message(order: dict, session: bool = False) -> ServiceBusMessage:
    return ServiceBusMessage(json.dumps(order, sort_keys=True), message_id=order["id"],
                             session_id=order["customerId"] if session else None,
                             subject="order.created", content_type="application/json",
                             application_properties={"type": "order.created"})


def parse(message) -> dict:
    try:
        order = json.loads(str(message))
    except ValueError as e:
        raise Permanent(f"not JSON: {str(message)[:60]}") from e
    if not isinstance(order, dict) or not {"id", "customerId", "item", "quantity"} <= set(order):
        raise Permanent("missing fields")
    return order


@dataclass
class Stats:
    completed: list = field(default_factory=list)
    abandoned: int = 0
    dead_lettered: list = field(default_factory=list)
    lock_lost: int = 0


def drain(receiver, handle, stats: Stats | None = None, max_messages: int = 1, max_wait_time: float = 2) -> Stats:
    """Receive until the queue (or session) is empty, settling each message once.

    One message per receive by default: all locks of a batch start at the receive, so the last
    messages of a big batch would lose theirs while they wait for their turn.
    """
    stats = stats or Stats()
    while batch := receiver.receive_messages(max_message_count=max_messages, max_wait_time=max_wait_time):
        for m in batch:
            try:
                _one(receiver, handle, m, stats)
            except MessageLockLostError:  # the handler outlived the lock: the broker delivers m again
                stats.lock_lost += 1
    return stats


def _one(receiver, handle, m, stats: Stats) -> None:
    try:
        order = parse(m)
        handle(order)
    except Permanent as e:
        receiver.dead_letter_message(m, reason="InvalidOrder", error_description=str(e)[:1024])
        stats.dead_lettered.append(m.message_id)
    except Exception:  # noqa: BLE001 - any other failure is worth a retry
        receiver.abandon_message(m)
        stats.abandoned += 1
    else:
        receiver.complete_message(m)
        stats.completed.append(order["id"])
