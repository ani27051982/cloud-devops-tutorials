"""An in-memory Service Bus with the azure-servicebus client's surface, for unit tests.

Author: Animesh Kumar Dubey

It implements the queue semantics the lesson relies on, as documented for Service Bus:

* peek-lock: a received message is locked for LockDuration; complete removes it, abandon
  (or an expired lock) makes it available again with delivery_count + 1; once it has been
  delivered MaxDeliveryCount times, the next abandon or lock expiry moves it to the
  dead-letter queue with reason ``MaxDeliveryCountExceeded``;
* receive-and-delete: the message is gone when received; nothing can be settled;
* sessions: messages with one session id are delivered in order, to one receiver at a time;
* duplicate detection on MessageId within the history window;
* time to live: an expired message is dead-lettered (``TTLExpiredException``) if the queue
  says so, else dropped.

It is a model, not an emulator: the same scenarios (``contract.py``) run against the real
Service Bus emulator in the integration tests, which is what keeps this model honest.
"""

from __future__ import annotations

import itertools
import time
import uuid
from typing import Callable

from azure.servicebus import NEXT_AVAILABLE_SESSION, ServiceBusMessage, ServiceBusReceiveMode, ServiceBusSubQueue
from azure.servicebus.exceptions import MessageLockLostError, OperationTimeoutError, SessionCannotBeLockedError

from .topology import QUEUES, seconds


class Received:
    """What a receiver hands out: the fields the lesson's code reads."""

    def __init__(self, entry: dict, locked: bool):
        self._entry = entry
        self.message_id = entry["message_id"]
        self.session_id = entry["session_id"]
        self.sequence_number = entry["seq"]
        self.delivery_count = entry["deliveries"]
        self.application_properties = dict(entry["props"])
        self.subject = entry["subject"]
        self.dead_letter_reason = entry.get("dl_reason")
        self.dead_letter_error_description = entry.get("dl_description")
        self.lock_token = entry["lock_token"] if locked else None

    def __str__(self) -> str:
        return self._entry["body"]


class _Queue:
    def __init__(self, name: str, props: dict):
        self.name, self.props = name, props
        self.active: list[dict] = []
        self.dead: list[dict] = []
        self.seen: dict[str, float] = {}
        self.session_owners: dict[str, object] = {}


class MemoryBus:
    """Stands in for ``ServiceBusClient``."""

    def __init__(self, queues: dict | None = None, clock: Callable[[], float] = time.monotonic):
        self.queues = {n: _Queue(n, p) for n, p in (queues or QUEUES).items()}
        self.clock = clock
        self._seq = itertools.count(1)

    # -- client surface -------------------------------------------------------
    def get_queue_sender(self, queue_name: str) -> "Sender":
        return Sender(self, self.queues[queue_name])

    def get_queue_receiver(self, queue_name: str, receive_mode=ServiceBusReceiveMode.PEEK_LOCK, session_id=None,
                           sub_queue=None, max_wait_time=None, **_) -> "Receiver":
        q = self.queues[queue_name]
        if sub_queue not in (None, ServiceBusSubQueue.DEAD_LETTER):
            raise ValueError(f"unsupported sub-queue {sub_queue}")
        if sub_queue is None and q.props["RequiresSession"] != (session_id is not None):
            raise ValueError(f"{queue_name}: session receivers {'required' if q.props['RequiresSession'] else 'not allowed'}")
        return Receiver(self, q, receive_mode, session_id, sub_queue == ServiceBusSubQueue.DEAD_LETTER)

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- broker ---------------------------------------------------------------
    def _send(self, q: _Queue, msg: ServiceBusMessage) -> None:
        now = self.clock()
        window = seconds(q.props["DuplicateDetectionHistoryTimeWindow"])
        if q.props["RequiresDuplicateDetection"] and msg.message_id:
            if now - q.seen.get(msg.message_id, -1e18) < window:
                return  # accepted by the broker and dropped: the sender cannot tell
            q.seen[msg.message_id] = now
        if q.props["RequiresSession"] and not msg.session_id:
            raise ValueError(f"{q.name} requires a session id on every message")
        ttl = seconds(q.props["DefaultMessageTimeToLive"])
        if msg.time_to_live:
            ttl = min(ttl, msg.time_to_live.total_seconds())
        q.active.append({"seq": next(self._seq), "body": str(msg), "message_id": msg.message_id or uuid.uuid4().hex,
                         "session_id": msg.session_id, "props": dict(msg.application_properties or {}),
                         "subject": msg.subject, "expires": now + ttl, "deliveries": 0,
                         "locked_until": None, "lock_token": None})

    def _dead_letter(self, q: _Queue, e: dict, reason: str, description: str) -> None:
        q.active.remove(e)
        e.update(dl_reason=reason, dl_description=description, locked_until=None)
        q.dead.append(e)

    def _housekeeping(self, q: _Queue) -> None:
        now = self.clock()
        for e in list(q.active):
            if e["expires"] <= now:
                if q.props["DeadLetteringOnMessageExpiration"]:
                    self._dead_letter(q, e, "TTLExpiredException", "The message expired and was dead lettered.")
                else:
                    q.active.remove(e)
            elif e["locked_until"] is not None and e["locked_until"] <= now:
                e["locked_until"] = None  # lock lost: available again
                self._maybe_max_delivery(q, e)

    def _maybe_max_delivery(self, q: _Queue, e: dict) -> None:
        if e["deliveries"] >= q.props["MaxDeliveryCount"]:
            self._dead_letter(q, e, "MaxDeliveryCountExceeded",
                              f"Message could not be consumed after {q.props['MaxDeliveryCount']} delivery attempts.")


class Sender:
    def __init__(self, bus: MemoryBus, q: _Queue):
        self.bus, self.q = bus, q

    def send_messages(self, messages) -> None:
        for m in messages if isinstance(messages, list) else [messages]:
            self.bus._send(self.q, m)

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Receiver:
    def __init__(self, bus: MemoryBus, q: _Queue, mode, session_id, dead_letter: bool):
        self.bus, self.q, self.mode, self.dead_letter = bus, q, mode, dead_letter
        self.session_id = None
        self._wanted_session = session_id

    # sessions are locked when the receiver opens, as in the SDK
    def __enter__(self):
        if self._wanted_session is not None and not self.dead_letter:
            self.bus._housekeeping(self.q)
            owners = self.q.session_owners
            if self._wanted_session == NEXT_AVAILABLE_SESSION:
                free = [e["session_id"] for e in self.q.active if e["session_id"] not in owners]
                if not free:
                    raise OperationTimeoutError(message="no session is available")
                self.session_id = free[0]
            elif self._wanted_session in owners:
                raise SessionCannotBeLockedError(message=f"session {self._wanted_session} is locked by another receiver")
            else:
                self.session_id = self._wanted_session
            owners[self.session_id] = self
        return self

    def __exit__(self, *exc):
        self.close()

    @property
    def session(self):
        """``receiver.session.session_id``, as in the SDK."""
        return self

    def close(self) -> None:
        if self.session_id is not None and self.q.session_owners.get(self.session_id) is self:
            del self.q.session_owners[self.session_id]

    def _candidates(self) -> list[dict]:
        if self.dead_letter:
            return list(self.q.dead)
        self.bus._housekeeping(self.q)
        out = [e for e in self.q.active if e["locked_until"] is None]
        if self.session_id is not None:
            out = [e for e in out if e["session_id"] == self.session_id]
            locked = [e for e in self.q.active if e["session_id"] == self.session_id and e["locked_until"] is not None]
            if locked:  # a session delivers in order: nothing after an unsettled message
                out = [e for e in out if e["seq"] < min(x["seq"] for x in locked)]
        return sorted(out, key=lambda e: e["seq"])

    def receive_messages(self, max_message_count: int = 1, max_wait_time=None) -> list[Received]:
        out = []
        for e in self._candidates()[:max_message_count]:
            store = self.q.dead if self.dead_letter else self.q.active
            if self.mode == ServiceBusReceiveMode.RECEIVE_AND_DELETE:
                store.remove(e)
                e["deliveries"] += 0 if self.dead_letter else 1
                out.append(Received(e, locked=False))
                continue
            e["deliveries"] += 0 if self.dead_letter else 1
            e["lock_token"] = uuid.uuid4().hex
            e["locked_until"] = self.bus.clock() + seconds(self.q.props["LockDuration"])
            out.append(Received(e, locked=True))
        return out

    def peek_messages(self, max_message_count: int = 1, **_) -> list[Received]:
        if not self.dead_letter:
            self.bus._housekeeping(self.q)
        store = self.q.dead if self.dead_letter else self.q.active
        return [Received(e, locked=False) for e in sorted(store, key=lambda e: e["seq"])[:max_message_count]]

    # -- settlement -----------------------------------------------------------
    def _entry(self, m: Received) -> dict:
        if self.mode == ServiceBusReceiveMode.RECEIVE_AND_DELETE:
            raise ValueError("The operation is only supported in 'PEEK_LOCK' receive mode.")
        self.bus._housekeeping(self.q)
        e = m._entry
        store = self.q.dead if self.dead_letter else self.q.active
        if e not in store or e["lock_token"] != m.lock_token or e["locked_until"] is None:
            raise MessageLockLostError(message="The lock on the message lock has expired.")
        return e

    def complete_message(self, m: Received) -> None:
        e = self._entry(m)
        (self.q.dead if self.dead_letter else self.q.active).remove(e)

    def abandon_message(self, m: Received) -> None:
        e = self._entry(m)
        e["locked_until"] = None
        if not self.dead_letter:
            self.bus._maybe_max_delivery(self.q, e)

    def dead_letter_message(self, m: Received, reason: str | None = None, error_description: str | None = None) -> None:
        e = self._entry(m)
        self.bus._dead_letter(self.q, e, reason, error_description)

