"""Regression: the admin API requests the topology turns into, and the first draft's findings.

Author: Animesh Kumar Dubey
"""

from google.protobuf import duration_pb2
from testkit import golden

from pubsub_lesson import load
from pubsub_lesson.topology import check, subscription_request


def plain(value):
    if isinstance(value, duration_pb2.Duration):
        return f"{value.seconds}s"
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return value


def test_subscription_requests():
    golden(__file__, "subscriptions.json",
           [plain(subscription_request("orders-prod", s)) for s in load()["subscriptions"]])


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", check(load("first-draft")))
