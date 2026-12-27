"""Unit: the order contract, idempotent ids and the at-least-once event handler.

Author: Animesh Kumar Dubey
"""

import json
from datetime import datetime, timezone

import pytest

from gcf_orders import Invalid, Transient, created_event, handle_created, order_id, parse_order

GOOD = {"customerId": "c-42", "lines": [{"sku": "A-1", "qty": 2, "unitPriceCents": 1250}, {"sku": "B-7", "qty": 1, "unitPriceCents": 99}]}


def test_parse_totals_in_cents():
    o = parse_order(GOOD, "key-000001")
    assert o["totalCents"] == 2599 and o["customerId"] == "c-42"


def test_same_key_same_id_and_no_key_random():
    assert order_id("key-000001") == order_id("key-000001") != order_id("key-000002")
    assert order_id(None) != order_id(None)


@pytest.mark.parametrize("body,key", [
    (None, None), ([], None), ({}, None), ({"customerId": "c", "lines": []}, None),
    ({"customerId": "c", "lines": [{"qty": 1, "unitPriceCents": 1}]}, None),
    ({"customerId": "c", "lines": [{"sku": "a", "qty": 0, "unitPriceCents": 1}]}, None),
    ({"customerId": "c", "lines": [{"sku": "a", "qty": 1, "unitPriceCents": 1.5}]}, None),
    ({"customerId": "c", "lines": [{"sku": "a", "qty": True, "unitPriceCents": 1}]}, None),  # a bool is an int in Python
    ({"customerId": "c", "lines": [{"sku": "a", "qty": 1, "unitPriceCents": 1}] * 51}, None),
    (GOOD, "short"),
])
def test_contract_violations(body, key):
    with pytest.raises(Invalid):
        parse_order(body, key)


def test_event_shape():
    e = created_event(parse_order(GOOD, "key-000001"), datetime(2026, 12, 18, 9, tzinfo=timezone.utc))
    assert e == {"type": "order.created", "orderId": order_id("key-000001"), "customerId": "c-42",
                 "totalCents": 2599, "at": "2026-12-18T09:00:00Z"}


def payload():
    return json.dumps(created_event(parse_order(GOOD, "key-000001"))).encode()


def test_duplicate_delivery_runs_once():
    seen, calls = set(), []
    assert handle_created(payload(), seen, calls.append) == "processed"
    assert handle_created(payload(), seen, calls.append) == "duplicate"
    assert len(calls) == 1


@pytest.mark.parametrize("bad", [b"not json", b'{"type": "order.cancelled"}', b"[]",
                                 b'{"type": "order.created"}', b'{"type": "order.created", "orderId": ["o-1"]}',
                                 b"[" * 100_000])
def test_malformed_is_acknowledged_not_retried(bad):
    seen = set()
    assert handle_created(bad, seen) == "rejected" and seen == set()


def test_transient_failure_is_retried_then_processed():
    seen, attempts = set(), []

    def flaky(event):
        attempts.append(event)
        if len(attempts) == 1:
            raise Transient("inventory unavailable")

    with pytest.raises(Transient):
        handle_created(payload(), seen, flaky)
    assert seen == set()
    assert handle_created(payload(), seen, flaky) == "processed" and len(attempts) == 2
