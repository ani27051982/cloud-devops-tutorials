"""Unit: the queue scenarios against the in-memory model, plus what only the model can show fast.

Author: Animesh Kumar Dubey

The same scenarios run against the Service Bus emulator in tests/integration.
"""

import datetime as dt

import pytest
from azure.servicebus import ServiceBusMessage, ServiceBusSubQueue

from sbus_lesson import contract
from sbus_lesson.consumer import order_message
from sbus_lesson.memory import MemoryBus


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


@pytest.fixture
def bus():
    clock = Clock()
    return MemoryBus(clock=clock), clock


@pytest.mark.parametrize("scenario", contract.SCENARIOS, ids=lambda f: f.__name__)
def test_scenario(bus, scenario):
    client, clock = bus
    scenario(client, 0, clock.sleep)


def test_expired_messages_are_dead_lettered_when_the_queue_says_so(bus):
    client, clock = bus
    m = order_message(contract.order(1))
    m.time_to_live = dt.timedelta(seconds=30)
    contract.send(client, "orders", m)
    clock.sleep(31)
    assert contract.receive_all(client, "orders", 0) == []
    dead = contract.receive_all(client, "orders", 0, sub_queue=ServiceBusSubQueue.DEAD_LETTER)
    assert dead[0].dead_letter_reason == "TTLExpiredException"


def test_duplicate_detection_forgets_after_its_window(bus):
    client, clock = bus
    o = contract.order(1)
    contract.send(client, "orders", order_message(o))
    contract.receive_all(client, "orders", 0)
    clock.sleep(11 * 60)  # window is 10 minutes
    contract.send(client, "orders", order_message(o))
    assert len(contract.receive_all(client, "orders", 0)) == 1  # the handler must still be idempotent


def test_session_queues_need_session_ids_and_session_receivers(bus):
    client, _ = bus
    with pytest.raises(ValueError):
        contract.send(client, "orders-by-customer", ServiceBusMessage("x"))
    with pytest.raises(ValueError):
        client.get_queue_receiver("orders-by-customer")
    with pytest.raises(ValueError):
        client.get_queue_receiver("orders", session_id="c-1")


def test_a_session_is_blocked_behind_its_unsettled_message(bus):
    client, _ = bus
    a = [contract.order(i, "c-a") for i in (1, 2)]
    contract.send(client, "orders-by-customer", *(order_message(o, session=True) for o in a))
    with client.get_queue_receiver("orders-by-customer", session_id="c-a") as r:
        first = r.receive_messages(max_message_count=1)
        assert r.receive_messages(max_message_count=1) == []  # order kept: 2 waits for 1
        r.abandon_message(first[0])
        assert [m.message_id for m in r.receive_messages(max_message_count=2)][0] == a[0]["id"]
