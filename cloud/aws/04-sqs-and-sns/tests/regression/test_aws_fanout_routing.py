"""Regression: which queue gets which event, and the rendered queue attributes.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from fanout.filter_policy import matches
from fanout.topology import QUEUES, queue_attributes

EVENTS = [
    {"type": "order.created", "quantity": 2, "channel": "web"},
    {"type": "order.created", "quantity": 1, "channel": "test"},
    {"type": "order.created", "quantity": 0, "channel": "web"},
    {"type": "order.cancelled", "quantity": 2, "channel": "web"},
    {"type": "order.shipped", "quantity": 2, "channel": "mobile"},
]


def test_routing_table():
    golden(__file__, "routing.json", [
        {"event": e, "queues": [q for q, cfg in QUEUES.items() if matches(cfg["filter"], e)]} for e in EVENTS])


def test_queue_attributes():
    golden(__file__, "queue-attributes.json",
           {q: queue_attributes(q, f"arn:aws:sqs:eu-west-1:123456789012:{q}-dlq") for q in QUEUES})
