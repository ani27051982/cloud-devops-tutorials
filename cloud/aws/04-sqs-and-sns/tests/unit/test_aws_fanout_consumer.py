"""Unit tests: the consumer against a deterministic fake queue (crashes, duplicates, poison).

Author: Animesh Kumar Dubey
"""

import json

import pytest
from fake_sqs import FakeSQS

from fanout.consumer import BUSY, DONE, Claim, Consumer, MemoryStore, event_of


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


class Killed(BaseException):
    """The process dies: no ``except Exception`` runs, so nothing is released or deleted."""


def test_a_worker_killed_mid_handler_does_not_lose_the_event():
    """Two events in one batch: the first takes 10 s, the worker dies inside the second.

    The second message is visible again 30 s after it was received, but its claim runs until
    40 s. The next worker must leave the message in the queue, not delete it as a duplicate.
    """
    seen = []

    def first_worker(e):
        q.now += 10
        if e["orderId"] == 2:
            raise Killed
        seen.append(e["orderId"])

    q, c = make(first_worker, max_receive=3)
    q.send(ev(1))
    q.send(ev(2))
    with pytest.raises(Killed):
        c.poll()
    second = Consumer(q, "q", lambda e: seen.append(e["orderId"]), c.store, visibility_s=30)
    q.now = 31  # the message is back, the dead worker's claim still runs
    second.poll()
    assert seen == [1] and len(q.messages) == 1 and second.stats.busy == 1
    q.now = q.messages[0].visible_at  # the claim has run out by the time the message returns
    second.poll()
    assert seen == [1, 2] and q.messages == [] and q.dlq == []


def test_a_copy_of_an_event_in_progress_waits_instead_of_being_deleted():
    seen = []

    def worker(e):
        q.send(ev(4))  # SNS delivers the event again while the first copy is being handled
        other.poll()
        assert other.stats.busy == 1 and len(q.messages) == 2
        seen.append(e["orderId"])

    q, c = make(worker)
    other = Consumer(q, "q", lambda e: seen.append("twice"), c.store, visibility_s=30)
    q.send(ev(4))
    c.poll()
    q.now = q.messages[0].visible_at
    other.poll()
    assert seen == [4] and other.stats.duplicates == 1 and q.messages == []


def test_a_worker_that_outlives_its_lease_cannot_release_the_next_workers_claim():
    now = [0.0]
    store = MemoryStore(clock=lambda: now[0])
    assert store.claim("e1", "slow", lease_s=30).mine
    now[0] = 31
    assert store.claim("e1", "next", lease_s=30).mine
    store.release("e1", "slow")  # the slow worker fails at last: the claim is no longer its own
    assert store.claim("e1", "third", lease_s=30) == Claim(BUSY, retry_in_s=30)
    store.done("e1")  # the slow worker's handler did succeed after all
    store.release("e1", "next")  # ... so a failure of the next one must not reopen the event
    assert store.claim("e1", "third", lease_s=30) == Claim(DONE)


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


def test_a_batch_is_finished_before_its_last_message_is_visible_again():
    """Every message of a batch hides from the moment of the receive; the handlers run one after another.

    Ten events of 5 s (billing's worst case) under a 30 s timeout: no message that was
    received and still waits for its turn may show up again for another consumer.
    """
    exposed = []

    def slow(e):
        q.now += 5
        exposed.extend(m.id for m in q.messages if m.receives and m.visible_at <= q.now)

    q, c = make(slow, visibility_s=30)
    for i in range(10):
        q.send(ev(i))
    while c.poll():
        pass
    assert exposed == [] and c.stats.processed == 10 and q.messages == [] and q.dlq == []


@pytest.mark.parametrize("body", ["{not json", '"text"', '{"orderId": 1}', '{"eventId": ["e-1"], "orderId": 1}',
                                  '{"Type": "Notification", "Message": "x"}'])
def test_a_malformed_message_does_not_stop_the_others(body):
    """It cannot be handled at all: it backs off to the DLQ like any failure, and the consumer goes on."""
    seen = []
    q, c = make(seen.append, max_receive=3)
    q.send(body)
    q.send(ev(1))
    for _ in range(4):
        c.poll()
        q.now += 60
    assert [e["orderId"] for e in seen] == [1] and c.stats.failed == 3
    assert [m.body for m in q.dlq] == [body] and q.messages == []


def test_a_failure_after_the_visibility_timeout_does_not_stop_the_consumer():
    """The message is already visible again: there is nothing left to hide, and SQS says MessageNotInflight."""
    def too_slow(e):
        q.now += 40 if e["orderId"] == 1 else 0
        if e["orderId"] == 1:
            raise TimeoutError
        seen.append(e["orderId"])

    seen = []
    q, c = make(too_slow, visibility_s=30)
    q.send(ev(1))
    q.send(ev(2))
    c.poll()
    assert seen == [2] and c.stats.failed == 1 and [m.body for m in q.messages] == [ev(1)]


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
    assert store.claim("e1", "a", lease_s=30).mine and store.claim("e1", "b", lease_s=30).state == BUSY
    now[0] = 31
    assert store.claim("e1", "b", lease_s=30).mine
    store.done("e1")
    now[0] = 10_000
    assert store.claim("e1", "c", lease_s=30).state == DONE


def test_sns_envelope_and_raw_delivery_give_the_same_event():
    raw = {"Body": ev(1)}
    wrapped = {"Body": json.dumps({"Type": "Notification", "MessageId": "x", "Message": ev(1)})}
    assert event_of(raw) == event_of(wrapped)
