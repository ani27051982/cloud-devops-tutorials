"""Unit: the CEL subset used by IAM conditions and workload identity attribute conditions.

Author: Animesh Kumar Dubey
"""

import pytest

from gcpiam_lesson.cel import CelError, evaluate, timestamp

ENV = {"request": {"time": timestamp("2026-12-18T10:00:00Z")},
       "resource": {"name": "projects/_/buckets/orders-exports/objects/finance/q4.csv", "type": "storage.googleapis.com/Object"},
       "assertion": {"repository": "acme/orders", "ref": "refs/heads/main", "repository_owner_id": "4711"}}


@pytest.mark.parametrize("expr,want", [
    ('resource.name.startsWith("projects/_/buckets/orders-exports/objects/finance/")', True),
    ('resource.name.endsWith(".csv") && resource.type == "storage.googleapis.com/Object"', True),
    ('request.time < timestamp("2027-01-01T00:00:00Z")', True),
    ('request.time >= timestamp("2027-01-01T00:00:00Z")', False),
    ('assertion.ref in ["refs/heads/main", "refs/heads/release"]', True),
    ('assertion.repository_owner_id == "4711" && assertion.ref == "refs/heads/main"', True),
    ('!(assertion.repository == "acme/orders")', False),
    ('false || true && false', False),  # && binds tighter than ||
    ('(false || true) && true', True),
    ("assertion.repository.contains('orders')", True),
    ('1 < 2', True),
])
def test_expressions(expr, want):
    assert evaluate(expr, ENV) is want


@pytest.mark.parametrize("expr", [
    'resource.name',                         # not a bool
    'resource.labels.env == "prod"',          # unknown field
    'api.getAttribute("x", "")',             # unknown name
    'resource.name.matches("^x")',           # unsupported function
    'request.time < "2027-01-01"',           # timestamp vs string
    'resource.name == "a" &&',               # truncated
    'resource.name == "a" ) ',               # stray token
    'resource.name == `a`',                  # unreadable
])
def test_unsupported_is_an_error_not_false(expr):
    with pytest.raises(CelError):
        evaluate(expr, ENV)
