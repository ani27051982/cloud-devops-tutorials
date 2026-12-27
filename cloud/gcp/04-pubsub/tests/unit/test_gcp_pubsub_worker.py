"""Unit: the worker's ack, nack, duplicate and lease-extension behaviour with a recording subscriber.

Author: Animesh Kumar Dubey
"""

import json
import time
from types import SimpleNamespace

import pytest
from google.api_core.exceptions import ServiceUnavailable

from pubsub_lesson.worker import Worker


class Recorder:
    def __init__(self, batches=()):
        self.calls, self.batches = [], list(batches)

    def acknowledge(self, subscription, ack_ids):
        self.calls.append(("ack", ack_ids[0]))

    def modify_ack_deadline(self, subscription, ack_ids, ack_deadline_seconds):
        self.calls.append(("modack", ack_ids[0], ack_deadline_seconds))

    def pull(self, subscription, max_messages, timeout):
        return SimpleNamespace(received_messages=self.batches.pop(0) if self.batches else [])


def received(ack_id, order_id, attempt=1, data=None):
    body = json.dumps(data or {"type": "order.created", "orderId": order_id}).encode()
    return SimpleNamespace(ack_id=ack_id, delivery_attempt=attempt,
                           message=SimpleNamespace(data=body, message_id="m-" + ack_id, attributes={"orderId": order_id}))


def test_success_is_acked_once_and_remembered():
    sub = Recorder()
    w = Worker(sub, "s", lambda e: None)
    assert w.process(received("a1", "o-1")) == "acked"
    assert w.process(received("a2", "o-1", attempt=2)) == "duplicate"
    assert sub.calls == [("ack", "a1"), ("ack", "a2")] and w.stats.processed == ["o-1"]


def test_a_failed_ack_does_not_run_the_order_again():
    """The work is done, the ack call fails: the message comes back and only the ack may be repeated."""
    class AckFailsOnce(Recorder):
        def acknowledge(self, subscription, ack_ids):
            super().acknowledge(subscription, ack_ids)
            if len(self.calls) == 1:
                raise ServiceUnavailable("connection reset")

    sub, handled = AckFailsOnce(), []
    w = Worker(sub, "s", handled.append)
    with pytest.raises(ServiceUnavailable):
        w.process(received("a1", "o-1"))
    assert w.process(received("a2", "o-1", attempt=2)) == "duplicate"
    assert len(handled) == 1 and sub.calls == [("ack", "a1"), ("ack", "a2")] and w.stats.processed == ["o-1"]


def test_a_worker_killed_in_the_handler_has_not_remembered_the_order():
    """No ack and no memory of the order, so the redelivered message is work, not a duplicate."""
    seen, sub, handled = set(), Recorder(), []

    def killed(e):
        raise KeyboardInterrupt  # not an Exception: nothing is settled, as in a killed process

    with pytest.raises(KeyboardInterrupt):
        Worker(sub, "s", killed, seen=seen).process(received("a1", "o-1"))
    assert sub.calls == [] and seen == set()
    assert Worker(sub, "s", handled.append, seen=seen).process(received("a2", "o-1", attempt=2)) == "acked"
    assert len(handled) == 1


def test_failure_is_nacked_and_not_remembered():
    sub = Recorder()

    def boom(e):
        raise RuntimeError("inventory down")

    w = Worker(sub, "s", boom)
    assert w.process(received("a1", "o-2")) == "nacked"
    assert sub.calls == [("modack", "a1", 0)] and "o-2" not in w.seen


def test_long_work_extends_the_lease():
    sub = Recorder()
    w = Worker(sub, "s", lambda e: time.sleep(0.35), ack_deadline=0.2)
    assert w.process(received("a1", "o-3")) == "acked"
    extensions = [c for c in sub.calls if c[0] == "modack"]
    assert len(extensions) >= 2 and all(c[2] == 0.2 for c in extensions)
    assert sub.calls[-1] == ("ack", "a1")  # nothing after the ack


def test_drain_processes_a_batch_and_records_attempts():
    batch = [received("a1", "o-1"), received("a2", "o-2", attempt=3), received("a3", "o-1", attempt=2)]
    w = Worker(Recorder([batch]), "s", lambda e: None)
    assert w.drain() == 3 and w.drain() == 0
    assert w.stats.processed == ["o-1", "o-2"] and w.stats.duplicates == 1
    assert w.stats.attempts == {"o-1": 2, "o-2": 3}
