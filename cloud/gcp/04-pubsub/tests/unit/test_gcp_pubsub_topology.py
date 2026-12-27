"""Unit: topology checks, filter syntax and the admin requests built from the config.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from pubsub_lesson import load
from pubsub_lesson.topology import check, filter_ok, seconds, subscription_request

CFG = load()


def worker(cfg):
    return next(s for s in cfg["subscriptions"] if s["name"] == "order-created-worker")


def test_lesson_topology_is_clean():
    assert check(CFG) == []


def test_first_draft_codes():
    assert [p.split()[0] for p in check(load("first-draft"))] == [f"PS00{i}" for i in range(3, 10)] + ["PS010"]


@pytest.mark.parametrize("mutate,code", [
    (lambda c: worker(c).update(topic="orders"), "PS001"),
    (lambda c: worker(c).pop("deadLetterPolicy"), "PS002"),
    (lambda c: worker(c)["deadLetterPolicy"].update(maxDeliveryAttempts=4), "PS003"),
    (lambda c: c["subscriptions"].pop(1), "PS004"),
    (lambda c: c["iam"].pop(0), "PS005"),
    (lambda c: c["processing"].update(p99Seconds=20), "PS006"),
    (lambda c: worker(c).pop("retryPolicy"), "PS007"),
    (lambda c: worker(c).pop("expirationPolicy"), "PS008"),
    (lambda c: worker(c).update(messageRetentionDuration="600s"), "PS009"),
    (lambda c: worker(c).update(filter="type = order.created"), "PS010"),
])
def test_each_rule(mutate, code):
    cfg = copy.deepcopy(CFG)
    mutate(cfg)
    assert {p.split()[0] for p in check(cfg)} == {code}


@pytest.mark.parametrize("expr,ok", [
    ('attributes.type = "order.created"', True),
    ('attributes.type != "order.cancelled"', True),
    ("attributes:priority", True),
    ('hasPrefix(attributes.region, "eu-")', True),
    ('attributes.type = "order.created" AND NOT attributes:test', True),
    ('(attributes.region = "eu" OR attributes.region = "uk") AND attributes:priority', True),
    ('attributes.type == "order.created"', False),
    ("data.total > 100", False),
    ('attributes:a AND attributes:b OR attributes:c', False),  # AND and OR need parentheses when mixed
    ('attributes:a AND (attributes:b OR NOT attributes:c)', True),
    ('(attributes:a AND attributes:b', False),
    ('attributes:a) AND (attributes:b', False),
    ('attributes:a attributes:b', False),
    ('AND attributes:a', False),
    ('attributes.note = "this AND that OR (more"', True),  # words inside a quoted value are not operators
    ('attributes.type = "' + "x" * 250 + '"', False),  # longer than 256 bytes
])
def test_filter_syntax(expr, ok):
    assert filter_ok(expr) is ok


def test_durations():
    assert seconds("604800s") == 7 * 86400
    with pytest.raises(ValueError):
        seconds("7d")


def test_request_has_every_setting():
    req = subscription_request("cdt-lessons", worker(CFG), prefix="t1-")
    assert req["name"] == "projects/cdt-lessons/subscriptions/t1-order-created-worker"
    assert req["dead_letter_policy"] == {"dead_letter_topic": "projects/cdt-lessons/topics/t1-order-created-dlq",
                                         "max_delivery_attempts": 5}
    assert req["retry_policy"]["minimum_backoff"].seconds == 10 and req["enable_message_ordering"] is True
    assert req["expiration_policy"] == {}
