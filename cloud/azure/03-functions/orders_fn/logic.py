"""Validation, ids and documents for the orders functions (no Azure imports).

Author: Animesh Kumar Dubey

The functions in ``function_app.py`` only move data between bindings and these
functions. Everything that can be wrong about an order is decided here.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid

FIELDS = {"item", "quantity"}


class Invalid(ValueError):
    pass


def parse_order(body: bytes) -> dict:
    """The orders contract: item 1-100 chars, quantity an integer 1-1000, nothing else."""
    try:
        data = json.loads(body or b"null")
    except (ValueError, RecursionError) as e:  # not JSON, not UTF-8, or thousands of nested brackets
        raise Invalid("body must be JSON") from e
    if not isinstance(data, dict):
        raise Invalid("body must be a JSON object")
    if set(data) - FIELDS:
        raise Invalid(f"unknown fields: {', '.join(sorted(set(data) - FIELDS))}")
    item, qty = data.get("item"), data.get("quantity")
    if not isinstance(item, str) or not 1 <= len(item.strip()) <= 100:
        raise Invalid("item must be a string of 1 to 100 characters")
    if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= 1000:
        raise Invalid("quantity must be an integer from 1 to 1000")
    return {"item": item.strip(), "quantity": qty}


def order_id(idempotency_key: str | None) -> str:
    """Same key, same id: a retried POST writes the same blob instead of a second order."""
    if idempotency_key:
        return hashlib.sha256(idempotency_key.encode()).hexdigest()[:16]
    return uuid.uuid4().hex[:16]


def created_event(oid: str, order: dict, now: dt.datetime) -> str:
    """The queue message: the blob output binding reads ``{id}`` from it."""
    return json.dumps({"id": oid, "type": "order.created", "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **order},
                      sort_keys=True)


def order_document(event: str) -> str:
    """What the queue-triggered function stores in orders/{id}.json."""
    e = json.loads(event)
    if e.get("type") != "order.created" or not e.get("id"):
        raise Invalid(f"not an order.created event: {event[:80]}")
    return json.dumps({"id": e["id"], "item": e["item"], "quantity": e["quantity"], "status": "NEW",
                       "createdAt": e["at"]}, sort_keys=True)


def problem(status: int, detail: str) -> str:
    return json.dumps({"status": status, "error": detail})
