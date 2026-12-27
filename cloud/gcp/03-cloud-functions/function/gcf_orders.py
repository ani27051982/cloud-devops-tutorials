"""The orders functions' logic, free of HTTP and Pub/Sub so it can be tested on its own.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone


class Invalid(ValueError):
    """The request breaks the contract: 400, never retried."""


class Transient(RuntimeError):
    """A dependency is down: let the platform retry."""


MAX_LINES = 50


def order_id(idempotency_key: str | None) -> str:
    """Same key, same id: a client retry does not create a second order."""
    if idempotency_key:
        if not 8 <= len(idempotency_key) <= 128:
            raise Invalid("Idempotency-Key must be 8..128 characters")
        return hashlib.sha256(idempotency_key.encode()).hexdigest()[:16]
    return uuid.uuid4().hex[:16]


def parse_order(body, idempotency_key: str | None) -> dict:
    if not isinstance(body, dict):
        raise Invalid("body must be a JSON object")
    customer = body.get("customerId")
    if not isinstance(customer, str) or not 1 <= len(customer) <= 128 or not customer.isprintable():
        raise Invalid("customerId must be 1..128 printable characters")  # it becomes the Pub/Sub ordering key
    lines = body.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_LINES:
        raise Invalid(f"lines must have 1..{MAX_LINES} entries")
    total = 0
    for i, line in enumerate(lines):
        if not isinstance(line, dict) or not isinstance(line.get("sku"), str):
            raise Invalid(f"lines[{i}].sku is required")
        qty, price = line.get("qty"), line.get("unitPriceCents")
        if type(qty) is not int or type(price) is not int or qty < 1 or price < 0:  # JSON true is an int to isinstance
            raise Invalid(f"lines[{i}] needs qty >= 1 and unitPriceCents >= 0 (integers)")
        total += qty * price
    return {"id": order_id(idempotency_key), "customerId": customer, "lines": lines, "totalCents": total}


def created_event(order: dict, now: datetime | None = None) -> dict:
    when = (now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
    return {"type": "order.created", "orderId": order["id"], "customerId": order["customerId"],
            "totalCents": order["totalCents"], "at": when}


def problem(status: int, detail: str) -> tuple[str, int, dict]:
    """An RFC 9457 problem response for Flask."""
    body = json.dumps({"type": "about:blank", "status": status, "detail": detail})
    return body, status, {"Content-Type": "application/problem+json"}


def reserve_stock(event: dict) -> None:
    """The downstream call the event handler makes (a seam for tests; a no-op here)."""


def handle_created(payload: bytes, seen: set[str], reserve=reserve_stock) -> str:
    """Process one order.created message: processed, duplicate or rejected.

    Pub/Sub delivers at least once, so an order that was handled before is acknowledged and
    skipped. The key is the order id, not the message id: a client that retries its POST
    publishes the same order again under a new message id. A malformed message is
    acknowledged too (retrying cannot fix it); a Transient error is raised so the platform
    redelivers.
    """
    try:
        event = json.loads(payload)
        if not isinstance(event, dict) or event.get("type") != "order.created" \
                or not isinstance(event.get("orderId"), str):
            raise ValueError("not an order.created event")
    except (ValueError, RecursionError):  # RecursionError: JSON nested too deeply to read
        return "rejected"
    if event["orderId"] in seen:
        return "duplicate"
    reserve(event)  # may raise Transient: not marked seen, so the retry runs it
    seen.add(event["orderId"])
    return "processed"
