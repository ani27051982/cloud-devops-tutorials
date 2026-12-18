"""Unit tests: the consumer against a deterministic fake queue (crashes, duplicates, poison).

Author: Animesh Kumar Dubey
"""

import json

from fake_sqs import FakeSQS

from fanout.consumer import Consumer, MemoryStore, event_of


def make(handler, **kw):
    q = FakeSQS(**kw)
    store = MemoryStore(clock=lambda: q.now)
    return q, Consumer(q, "q", handler, store, visibility_s=int(q.visibility_s), backoff_base_s=5)


def ev(i, **extra):
    return json.dumps({"eventId": f"e{i}", "type": "order.created", "orderId": i, **extra})


def test_each_event_is_handled_once_and_deleted():
    seen = []
    q, c = make(seen.append)
    for i in range(3):
        q.send(ev(i))
    while c.poll():
        pass
    assert [e["orderId"] for e in seen] == [0, 1, 2] and q.messages == []


def test_duplicate_delivery_is_skipped_not_reprocessed():
    seen = []
    q, c = make(seen.append)
    q.send(ev(1))
    q.send(ev(1))  # SNS delivered twice, or a producer retried
    c.poll()
    assert len(seen) == 1 and c.stats.duplicates == 1 and q.messages == []


def test_crash_after_side_effect_before_delete_is_safe():
    """The consumer dies after marking done; the message comes back and is deleted as a duplicate."""
    seen = []
    q, c = make(seen.append)
    q.send(ev(7))
    m = q.receive_message("q")["Messages"][0]
    c.handler(event_of(m))
    c.store.done("e7")  # ... and the process is killed before DeleteMessage
    q.now += 31  # visibility timeout ends
    c.poll()
    assert len(seen) == 1 and c.stats.duplicates == 1 and q.messages == []


def test_failures_back_off_then_land_in_the_dlq_after_max_receive():
    def boom(_):
        raise RuntimeError("payment service down")

    q, c = make(boom, max_receive=3)
    q.send(ev(9))
    delays = []
    for _ in range(10):
        before = q.now
        c.poll()
        if q.messages:
            delays.append(q.messages[0].visible_at - before)
            q.now = q.messages[0].visible_at
    assert delays[:3] == [5, 10, 20]  # exponential backoff through ChangeMessageVisibility
    assert c.stats.failed == 3 and [json.loads(m.body)["eventId"] for m in q.dlq] == ["e9"]


def test_a_failed_attempt_releases_its_claim_so_the_retry_can_run():
    calls = []

    def flaky(e):
        calls.append(e)
        if len(calls) == 1:
            raise TimeoutError

    q, c = make(flaky)
    q.send(ev(3))
    c.poll()
    q.now += 5
    c.poll()
    assert len(calls) == 2 and c.stats.processed == 1 and q.messages == []


def test_an_expired_lease_lets_another_consumer_take_over():
    store = MemoryStore(clock=lambda: now[0])
    now = [0.0]
    assert store.claim("e1", lease_s=30) and not store.claim("e1", lease_s=30)
    now[0] = 31
    assert store.claim("e1", lease_s=30)
    store.done("e1")
    now[0] = 10_000
    assert not store.claim("e1", lease_s=30)


def test_sns_envelope_and_raw_delivery_give_the_same_event():
    raw = {"Body": ev(1)}
    wrapped = {"Body": json.dumps({"Type": "Notification", "MessageId": "x", "Message": ev(1)})}
    assert event_of(raw) == event_of(wrapped)
