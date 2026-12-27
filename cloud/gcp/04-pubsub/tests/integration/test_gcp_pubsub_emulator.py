"""Integration: the topology, filter, ordering keys, ack deadlines and dead-lettering in the Pub/Sub emulator.

Author: Animesh Kumar Dubey

Each test creates the lesson's topology under its own name prefix. The retry backoff is
shortened to 1-2 s so dead-lettering takes seconds; ack deadlines keep the emulator's
10 s minimum, so two tests wait about that long on purpose.
"""

import copy
import json
import os
import threading
import time
import uuid

import pytest
from google.cloud import pubsub_v1

from pubsub_lesson import load
from pubsub_lesson.topology import apply
from pubsub_lesson.worker import Worker

PROJECT = "cdt-lessons"


@pytest.fixture(scope="module")
def clients(pubsub_emulator_host):
    old = os.environ.get("PUBSUB_EMULATOR_HOST")
    os.environ["PUBSUB_EMULATOR_HOST"] = pubsub_emulator_host
    opts = pubsub_v1.types.PublisherOptions(enable_message_ordering=True)
    yield pubsub_v1.PublisherClient(publisher_options=opts), pubsub_v1.SubscriberClient()
    if old is None:
        os.environ.pop("PUBSUB_EMULATOR_HOST", None)
    else:
        os.environ["PUBSUB_EMULATOR_HOST"] = old


@pytest.fixture
def topo(clients):
    cfg = copy.deepcopy(load())
    for s in cfg["subscriptions"]:
        if "retryPolicy" in s:
            s["retryPolicy"] = {"minimumBackoff": "1s", "maximumBackoff": "2s"}
        if s["name"] == "order-created-worker":
            s["ackDeadlineSeconds"] = 10
    pub, sub = clients
    paths = apply(cfg, pub, sub, PROJECT, prefix=f"t{uuid.uuid4().hex[:6]}-")
    return pub, sub, paths


def publish(pub, topic, order_id, key="", kind="order.created"):
    data = json.dumps({"type": kind, "orderId": order_id}).encode()
    return pub.publish(topic, data, ordering_key=key, type=kind, orderId=order_id).result(timeout=20)


def pull_all(sub, path, want, timeout=30, ack=True):
    got, deadline = [], time.monotonic() + timeout
    while len(got) < want and time.monotonic() < deadline:
        batch = sub.pull(subscription=path, max_messages=50, timeout=10).received_messages
        if ack and batch:
            sub.acknowledge(subscription=path, ack_ids=[r.ack_id for r in batch])
        got += batch
    return got


def test_topology_is_created_as_configured(topo):
    _, sub, paths = topo
    s = sub.get_subscription(subscription=paths["order-created-worker"])
    assert s.filter == 'attributes.type = "order.created"' and s.enable_message_ordering
    assert s.dead_letter_policy.max_delivery_attempts == 5
    assert s.dead_letter_policy.dead_letter_topic == paths["order-created-dlq"]
    assert s.ack_deadline_seconds == 10


def test_filter_delivers_only_order_created(topo):
    pub, sub, paths = topo
    publish(pub, paths["order-created"], "o-1")
    publish(pub, paths["order-created"], "o-2", kind="order.cancelled")
    publish(pub, paths["order-created"], "o-3")
    got = pull_all(sub, paths["order-created-worker"], 2)
    assert sorted(r.message.attributes["orderId"] for r in got) == ["o-1", "o-3"]
    assert sub.pull(subscription=paths["order-created-worker"], max_messages=10, timeout=3).received_messages == []


def test_ordering_keys_keep_each_customers_order(topo):
    pub, sub, paths = topo
    for i in range(5):
        for customer in ("c-1", "c-2", "c-3"):
            publish(pub, paths["order-created"], f"{customer}-{i}", key=customer)
    got = pull_all(sub, paths["order-created-worker"], 15)
    by_key = {}
    for r in got:
        by_key.setdefault(r.message.ordering_key, []).append(r.message.attributes["orderId"])
    assert by_key == {c: [f"{c}-{i}" for i in range(5)] for c in ("c-1", "c-2", "c-3")}


def test_poison_message_goes_to_the_dead_letter_topic_after_5_attempts(topo):
    pub, sub, paths = topo

    def always_fails(event):
        raise ValueError("cannot process")

    w = Worker(sub, paths["order-created-worker"], always_fails, ack_deadline=10)
    publish(pub, paths["order-created"], "o-poison")
    deadline = time.monotonic() + 60
    dead = []
    while not dead and time.monotonic() < deadline:
        w.drain(timeout=5)
        dead = sub.pull(subscription=paths["order-created-dlq-inspect"], max_messages=5, timeout=3).received_messages
    assert dead, "nothing reached the dead-letter topic"
    attrs = dead[0].message.attributes
    assert attrs["orderId"] == "o-poison" and attrs["CloudPubSubDeadLetterSourceDeliveryCount"] == "5"
    assert w.stats.nacked == 5 and w.stats.attempts["o-poison"] == 5


def test_redelivered_duplicate_is_processed_once(topo):
    pub, sub, paths = topo
    handled = []
    w = Worker(sub, paths["order-created-worker"], handled.append)
    publish(pub, paths["order-created"], "o-dup")
    publish(pub, paths["order-created"], "o-dup")  # a publisher retry after a lost response
    deadline = time.monotonic() + 20
    while w.stats.duplicates + len(w.stats.processed) < 2 and time.monotonic() < deadline:
        w.drain(timeout=5)
    assert [e["orderId"] for e in handled] == ["o-dup"] and w.stats.duplicates == 1


def test_a_busy_worker_does_not_hold_messages_it_has_not_started(topo):
    """Two orders of 7 s each, deadline 10 s. A worker that pulled both would start the second after 7 s
    with 3 s left, and the other worker would get it again at 10 s while the first is still on it."""
    pub, sub, paths = topo
    handled = []

    def handle(event):
        handled.append(event["orderId"])
        time.sleep(7)

    def run():  # its own process in production, so its own memory of processed orders
        w, deadline = Worker(sub, paths["order-created-worker"], handle, ack_deadline=10), time.monotonic() + 18
        while time.monotonic() < deadline:
            w.drain(timeout=3)

    publish(pub, paths["order-created"], "o-first")
    publish(pub, paths["order-created"], "o-second")
    workers = [threading.Thread(target=run) for _ in range(2)]
    for t in workers:
        t.start()
        time.sleep(1)  # the first worker pulls before the second starts
    for t in workers:
        t.join()
    assert sorted(handled) == ["o-first", "o-second"]


def test_unacked_message_comes_back_after_the_ack_deadline(topo):
    pub, sub, paths = topo
    publish(pub, paths["order-created"], "o-slow")
    first = pull_all(sub, paths["order-created-worker"], 1, ack=False)
    assert first[0].delivery_attempt == 1
    time.sleep(12)  # deadline 10 s, no ack, no extension
    again = pull_all(sub, paths["order-created-worker"], 1)
    assert again[0].message.message_id == first[0].message.message_id and again[0].delivery_attempt == 2


def test_lease_extension_keeps_slow_work_from_being_redelivered(topo):
    pub, sub, paths = topo
    w = Worker(sub, paths["order-created-worker"], lambda e: time.sleep(13), ack_deadline=10)
    publish(pub, paths["order-created"], "o-long")
    assert w.drain(timeout=10) == 1 and w.stats.processed == ["o-long"]
    assert sub.pull(subscription=paths["order-created-worker"], max_messages=5, timeout=3).received_messages == []
