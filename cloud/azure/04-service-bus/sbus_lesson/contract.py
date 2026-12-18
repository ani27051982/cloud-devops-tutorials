"""Queue behaviours the lesson depends on, as scenarios that run against any client.

Author: Animesh Kumar Dubey

``client`` is either ``ServiceBusClient`` (the emulator, in the integration tests) or
``MemoryBus`` (the unit tests). ``sleep`` waits real seconds for the emulator and moves a
fake clock for the model. ``wait`` is how long a receive may block (the emulator needs a
moment; the model answers at once).

Every scenario purges the queues it uses first, because the emulator's queues are
fixed by Config.json and shared by all scenarios.
"""

from __future__ import annotations

import uuid

from azure.servicebus import NEXT_AVAILABLE_SESSION, ServiceBusMessage, ServiceBusReceiveMode, ServiceBusSubQueue
from azure.servicebus.exceptions import MessageLockLostError, OperationTimeoutError, ServiceBusError

from .consumer import Stats, drain, order_message


def order(n: int, customer: str = "c-1") -> dict:
    return {"id": f"o-{uuid.uuid4().hex[:8]}-{n}", "customerId": customer, "item": "book", "quantity": n}


def send(client, queue: str, *messages) -> None:
    with client.get_queue_sender(queue) as s:
        s.send_messages(list(messages))


def receive_all(client, queue: str, wait: float, **kw) -> list:
    out = []
    with client.get_queue_receiver(queue, max_wait_time=wait, **kw) as r:
        while batch := r.receive_messages(max_message_count=20, max_wait_time=wait):
            out += batch
            if r_mode_locks(kw):
                for m in batch:
                    r.complete_message(m)
    return out


def r_mode_locks(kw) -> bool:
    return kw.get("receive_mode", ServiceBusReceiveMode.PEEK_LOCK) == ServiceBusReceiveMode.PEEK_LOCK


def purge(client, queue: str, wait: float, sessions: bool = False) -> None:
    delete = ServiceBusReceiveMode.RECEIVE_AND_DELETE
    receive_all(client, queue, wait, receive_mode=delete, sub_queue=ServiceBusSubQueue.DEAD_LETTER)
    if not sessions:
        receive_all(client, queue, wait, receive_mode=delete)
        return
    while True:
        try:
            with client.get_queue_receiver(queue, session_id=NEXT_AVAILABLE_SESSION, receive_mode=delete,
                                           max_wait_time=wait) as r:
                while r.receive_messages(max_message_count=20, max_wait_time=wait):
                    pass
        except OperationTimeoutError:
            return


# ---------------------------------------------------------------------------
def peek_lock_then_complete(client, wait: float, sleep) -> None:
    purge(client, "orders", wait)
    orders = [order(i) for i in (1, 2, 3)]
    send(client, "orders", *(order_message(o) for o in orders))
    with client.get_queue_receiver("orders", max_wait_time=wait) as r:
        stats = drain(r, lambda o: None, max_wait_time=wait)
    assert sorted(stats.completed) == sorted(o["id"] for o in orders)
    with client.get_queue_receiver("orders", max_wait_time=wait) as r:
        assert r.peek_messages(max_message_count=10) == []


def abandon_until_dead_lettered(client, wait: float, sleep) -> None:
    """A dependency is down: every attempt fails; after 5 deliveries the broker dead-letters it."""
    purge(client, "orders", wait)
    o = order(1)
    send(client, "orders", order_message(o))
    stats = Stats()

    def down(_):
        raise ConnectionError("payment service down")
    with client.get_queue_receiver("orders", max_wait_time=wait) as r:
        for _ in range(5):
            drain(r, down, stats, max_wait_time=wait)
    assert stats.abandoned == 5 and stats.completed == []
    dead = receive_all(client, "orders", wait, sub_queue=ServiceBusSubQueue.DEAD_LETTER)
    assert [m.message_id for m in dead] == [o["id"]]
    assert dead[0].dead_letter_reason == "MaxDeliveryCountExceeded"


def bad_message_is_dead_lettered_at_once(client, wait: float, sleep) -> None:
    purge(client, "orders", wait)
    send(client, "orders", ServiceBusMessage("not an order", message_id=f"bad-{uuid.uuid4().hex[:8]}"))
    with client.get_queue_receiver("orders", max_wait_time=wait) as r:
        stats = drain(r, lambda o: None, max_wait_time=wait)
    assert len(stats.dead_lettered) == 1 and stats.abandoned == 0
    dead = receive_all(client, "orders", wait, sub_queue=ServiceBusSubQueue.DEAD_LETTER)
    assert dead[0].dead_letter_reason == "InvalidOrder" and "not JSON" in dead[0].dead_letter_error_description


def receive_and_delete_loses_unprocessed_messages(client, wait: float, sleep) -> None:
    purge(client, "orders", wait)
    send(client, "orders", order_message(order(1)))
    with client.get_queue_receiver("orders", receive_mode=ServiceBusReceiveMode.RECEIVE_AND_DELETE,
                                   max_wait_time=wait) as r:
        got = r.receive_messages(max_message_count=1, max_wait_time=wait)
        assert len(got) == 1
        try:
            r.complete_message(got[0])
            raise AssertionError("nothing can be settled in receive-and-delete mode")
        except ValueError:
            pass
    # the consumer "crashed" here: the message is gone, no retry, no dead letter
    assert receive_all(client, "orders", wait) == []


def expired_lock_redelivers(client, wait: float, sleep) -> None:
    purge(client, "orders-fast-lock", wait)
    send(client, "orders-fast-lock", order_message(order(1)))
    with client.get_queue_receiver("orders-fast-lock", max_wait_time=wait) as r:
        first = r.receive_messages(max_message_count=1, max_wait_time=wait)[0]
        sleep(7)  # LockDuration is 5 s; the consumer took longer and never settled
        again = r.receive_messages(max_message_count=1, max_wait_time=wait)
        assert [m.message_id for m in again] == [first.message_id] and again[0].delivery_count == first.delivery_count + 1
        try:
            r.complete_message(first)  # the old lock is gone
            raise AssertionError("settling with a lost lock must fail")
        except MessageLockLostError:
            pass
        r.complete_message(again[0])


def duplicate_message_id_is_dropped(client, wait: float, sleep) -> None:
    purge(client, "orders", wait)
    o = order(1)
    send(client, "orders", order_message(o))
    send(client, "orders", order_message(o))  # a retried send after a timeout
    got = receive_all(client, "orders", wait)
    assert [m.message_id for m in got] == [o["id"]]


def sessions_keep_each_customer_in_order(client, wait: float, sleep) -> None:
    purge(client, "orders-by-customer", wait, sessions=True)
    a = [order(i, "c-a") for i in (1, 2, 3)]
    b = [order(i, "c-b") for i in (1, 2)]
    send(client, "orders-by-customer", *(order_message(o, session=True) for o in (a[0], b[0], a[1], b[1], a[2])))
    with client.get_queue_receiver("orders-by-customer", session_id="c-a", max_wait_time=wait) as ra:
        seen = drain(ra, lambda o: None, max_wait_time=wait).completed
        assert seen == [o["id"] for o in a]
    with client.get_queue_receiver("orders-by-customer", session_id=NEXT_AVAILABLE_SESSION, max_wait_time=wait) as rb:
        assert rb.session.session_id == "c-b"
        assert drain(rb, lambda o: None, max_wait_time=wait).completed == [o["id"] for o in b]


def a_session_has_one_receiver_at_a_time(client, wait: float, sleep) -> None:
    purge(client, "orders-by-customer", wait, sessions=True)
    send(client, "orders-by-customer", order_message(order(1, "c-z"), session=True))
    with client.get_queue_receiver("orders-by-customer", session_id="c-z", max_wait_time=wait) as first:
        first.receive_messages(max_message_count=1, max_wait_time=wait)
        try:
            with client.get_queue_receiver("orders-by-customer", session_id="c-z", max_wait_time=wait) as second:
                second.receive_messages(max_message_count=1, max_wait_time=wait)
            raise AssertionError("a second receiver must not get a locked session")
        except ServiceBusError:
            pass


SCENARIOS = [peek_lock_then_complete, abandon_until_dead_lettered, bad_message_is_dead_lettered_at_once,
             receive_and_delete_loses_unprocessed_messages, expired_lock_redelivers, duplicate_message_id_is_dropped,
             sessions_keep_each_customer_in_order, a_session_has_one_receiver_at_a_time]
