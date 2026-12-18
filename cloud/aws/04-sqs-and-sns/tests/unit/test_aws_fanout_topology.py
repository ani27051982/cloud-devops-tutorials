"""Unit tests: filter policies and the queue settings that make redrive and retries work.

Author: Animesh Kumar Dubey
"""

import json

import pytest

from fanout.filter_policy import combinations, matches
from fanout.topology import DLQ_RETENTION_DAYS, QUEUES, queue_attributes, queue_policy, visibility_timeout

SHIP = QUEUES["shipping"]["filter"]


@pytest.mark.parametrize("attrs,expected", [
    ({"type": "order.created", "quantity": 2, "channel": "web"}, True),
    ({"type": "order.created", "quantity": 2, "channel": "test"}, False),
    ({"type": "order.cancelled", "quantity": 2, "channel": "web"}, False),
    ({"type": "order.created", "quantity": 0, "channel": "web"}, False),
    ({"type": "order.created", "channel": "web"}, False),
    ({"type": "order.created", "quantity": 2}, False),
])
def test_shipping_only_gets_real_created_orders(attrs, expected):
    assert matches(SHIP, attrs) is expected


@pytest.mark.parametrize("policy,attrs,expected", [
    ({"store": [{"prefix": "eu-"}]}, {"store": "eu-west"}, True),
    ({"store": [{"suffix": "-west"}]}, {"store": "eu-west"}, True),
    ({"store": [{"equals-ignore-case": "EU-WEST"}]}, {"store": "eu-west"}, True),
    ({"store": [{"anything-but": {"prefix": "test-"}}]}, {"store": "test-1"}, False),
    ({"coupon": [{"exists": False}]}, {}, True),
    ({"coupon": [{"exists": True}]}, {}, False),
    ({"price": [{"numeric": [">=", 10, "<", 100]}]}, {"price": "99.5"}, True),
    ({"price": [{"numeric": [">=", 10, "<", 100]}]}, {"price": "100"}, False),
    ({"price": [100]}, {"price": "100.0"}, True),
    ({"type": ["a", "b"]}, {"type": "b"}, True),
])
def test_filter_operators(policy, attrs, expected):
    assert matches(policy, attrs) is expected


def test_policies_stay_inside_the_sns_limits():
    for q in QUEUES.values():
        if q["filter"]:
            assert len(q["filter"]) <= 5 and combinations(q["filter"]) <= 150


def test_visibility_is_six_times_processing_and_long_polling_is_on():
    for name in QUEUES:
        attrs = queue_attributes(name, "arn:aws:sqs:eu-west-1:123456789012:x-dlq")
        assert int(attrs["VisibilityTimeout"]) == visibility_timeout(name) == 6 * QUEUES[name]["processing_s"]
        assert attrs["ReceiveMessageWaitTimeSeconds"] == "20"


def test_dlq_outlives_its_source_queue():
    for q in QUEUES.values():
        assert DLQ_RETENTION_DAYS > q["retention_days"] or q["retention_days"] == DLQ_RETENTION_DAYS == 14


def test_redrive_policy_points_at_the_dlq_with_the_queue_limit():
    rp = json.loads(queue_attributes("billing", "arn:dlq")["RedrivePolicy"])
    assert rp == {"deadLetterTargetArn": "arn:dlq", "maxReceiveCount": 3}


def test_queue_policy_admits_only_the_topic():
    st = queue_policy("arn:q", "arn:topic")["Statement"][0]
    assert st["Principal"] == {"Service": "sns.amazonaws.com"} and st["Condition"] == {
        "ArnEquals": {"aws:SourceArn": "arn:topic"}}
