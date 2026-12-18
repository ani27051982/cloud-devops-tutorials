"""The single-table design for orders: entities, keys, access patterns and cursors.

Author: Animesh Kumar Dubey

| Entity          | PK                 | SK                               | GSI1PK / GSI1SK                     | GSI2PK / GSI2SK      |
|-----------------|--------------------|----------------------------------|-------------------------------------|----------------------|
| Customer        | ``CUSTOMER#<c>``   | ``#PROFILE``                     |                                     |                      |
| Order summary   | ``CUSTOMER#<c>``   | ``ORDER#<createdAt>#<orderId>``  |                                     |                      |
| Order header    | ``ORDER#<id>``     | ``#META``                        | ``STATUS#<s>`` / ``<createdAt>#<id>`` | ``FLAGGED`` / ``<id>`` (sparse) |
| Order line      | ``ORDER#<id>``     | ``LINE#<nnn>``                   |                                     |                      |

``#`` sorts before letters, so ``#PROFILE`` and ``#META`` come first in their item
collections and a single ``Query`` returns the parent and its children in order.
Timestamps are ISO 8601 UTC with fixed width, so string order is time order.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from decimal import Decimal

STATUSES = ("NEW", "PAID", "SHIPPED", "CANCELLED")
TRANSITIONS = {"NEW": {"PAID", "CANCELLED"}, "PAID": {"SHIPPED", "CANCELLED"}, "SHIPPED": set(), "CANCELLED": set()}

# access pattern -> (index, key condition), checked against table.json by the unit tests
ACCESS_PATTERNS = {
    "customer profile and orders, newest first": ("table", "PK = CUSTOMER#<c>"),
    "a customer's orders, paginated": ("table", "PK = CUSTOMER#<c> AND begins_with(SK, ORDER#)"),
    "one order with its lines": ("table", "PK = ORDER#<id>"),
    "orders in a status, oldest first": ("GSI1", "GSI1PK = STATUS#<s>"),
    "orders created in a status since a time": ("GSI1", "GSI1PK = STATUS#<s> AND GSI1SK >= <time>"),
    "flagged orders (sparse index)": ("GSI2", "GSI2PK = FLAGGED"),
}


def customer_pk(customer_id: str) -> str:
    return f"CUSTOMER#{customer_id}"


def order_pk(order_id: str) -> str:
    return f"ORDER#{order_id}"


def summary_sk(created_at: str, order_id: str) -> str:
    return f"ORDER#{created_at}#{order_id}"


def line_sk(n: int) -> str:
    return f"LINE#{n:03d}"


def status_gsi(status: str, created_at: str, order_id: str) -> dict:
    return {"GSI1PK": f"STATUS#{status}", "GSI1SK": f"{created_at}#{order_id}"}


def order_items(order_id: str, customer_id: str, created_at: str, lines: list[dict]) -> list[dict]:
    """Every item one order writes: header, one item per line, the customer's summary."""
    total = sum(Decimal(str(l["price"])) * l["quantity"] for l in lines)
    header = {"PK": order_pk(order_id), "SK": "#META", "type": "order", "orderId": order_id,
              "customerId": customer_id, "createdAt": created_at, "status": "NEW", "version": 1,
              "total": total, **status_gsi("NEW", created_at, order_id)}
    line_items = [{"PK": order_pk(order_id), "SK": line_sk(i + 1), "type": "line", "item": l["item"],
                   "quantity": l["quantity"], "price": Decimal(str(l["price"]))} for i, l in enumerate(lines)]
    summary = {"PK": customer_pk(customer_id), "SK": summary_sk(created_at, order_id), "type": "orderSummary",
               "orderId": order_id, "total": total, "status": "NEW", "lines": len(lines)}
    return [header, *line_items, summary]


def can_move(src: str, dst: str) -> bool:
    return dst in TRANSITIONS.get(src, set())


# ---------------------------------------------------------------------------
# pagination cursors: opaque to clients, tamper-proof, bound to one query
# ---------------------------------------------------------------------------
class BadCursor(ValueError):
    pass


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def to_cursor(last_key: dict | None, query_id: str, secret: bytes) -> str | None:
    if not last_key:
        return None
    payload = json.dumps({"q": query_id, "k": last_key}, sort_keys=True, separators=(",", ":"), default=_default)
    sig = hmac.new(secret, payload.encode(), hashlib.sha256).digest()[:16]
    return base64.urlsafe_b64encode(sig + payload.encode()).decode().rstrip("=")


def from_cursor(cursor: str | None, query_id: str, secret: bytes) -> dict | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    except ValueError as e:
        raise BadCursor("not a cursor") from e
    sig, payload = raw[:16], raw[16:]
    if not hmac.compare_digest(sig, hmac.new(secret, payload, hashlib.sha256).digest()[:16]):
        raise BadCursor("cursor was modified")
    data = json.loads(payload)
    if data["q"] != query_id:
        raise BadCursor("cursor belongs to another query")
    return data["k"]


def item_size(item: dict) -> int:
    """DynamoDB's item size: attribute names plus values (UTF-8), numbers about 1 byte per 2 digits."""
    size = 0
    for k, v in item.items():
        size += len(k.encode())
        if isinstance(v, str):
            size += len(v.encode())
        elif isinstance(v, (int, Decimal)) and not isinstance(v, bool):
            size += 1 + (len(str(v).replace("-", "").replace(".", "")) + 1) // 2
        elif isinstance(v, bool) or v is None:
            size += 1
        else:
            size += len(json.dumps(v, default=_default).encode())
    return size
