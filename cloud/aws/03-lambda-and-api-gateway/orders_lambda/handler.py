"""The orders API as one Lambda function behind API Gateway (HTTP API payload 2.0 or REST 1.0).

Author: Animesh Kumar Dubey

Routes and validation follow apps/orders/contract.md: ``GET /orders``, ``POST /orders``
(``{"item": 1-100 chars, "quantity": 1-1000}``, unknown fields rejected),
``GET /orders/{id}``. Orders live in DynamoDB when ``ORDERS_TABLE`` is set, in memory
otherwise (unit tests). ``POST`` honours an ``Idempotency-Key`` header, so a client
retry after a timeout does not create a second order.

Everything created at import time (the boto3 resource) is reused by every invocation
of a warm execution environment; only the first request pays for it (cold start).
"""

from __future__ import annotations

import base64
import json
import os
import random
import re
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

_ID = re.compile(r"^/orders/([^/]+)$")
_store: "Store | None" = None


# ---------------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------------
class MemoryStore:
    def __init__(self) -> None:
        self.orders: dict[int, dict] = {}
        self.keys: dict[str, int] = {}
        self.lock = threading.Lock()  # local_api.py serves threads; Lambda runs one event at a time

    def create(self, item: str, quantity: int, idem_key: str | None) -> tuple[dict, bool]:
        with self.lock:
            if idem_key and idem_key in self.keys:
                return self.orders[self.keys[idem_key]], False
            oid = len(self.orders) + 1
            order = {"id": oid, "item": item, "quantity": quantity, "createdAt": _now()}
            self.orders[oid] = order
            if idem_key:
                self.keys[idem_key] = oid
            return order, True

    def get(self, oid: int) -> dict | None:
        return self.orders.get(oid)

    def all(self) -> list[dict]:
        return [self.orders[k] for k in sorted(self.orders)]


class DynamoStore:
    """One table, three item types: ``ORDER#<id>``, ``COUNTER`` and ``IDEMPOTENCY#<key>``."""

    ATTEMPTS = 5  # of one transaction, when it only collided with another one

    def __init__(self, table_name: str) -> None:
        import boto3  # in the Lambda runtime; AWS_ENDPOINT_URL points it at Moto in tests

        self.table = boto3.resource("dynamodb").Table(table_name)
        self.client = self.table.meta.client

    def _next_id(self) -> int:
        resp = self.table.update_item(Key={"pk": "COUNTER"}, UpdateExpression="ADD next_id :one",
                                      ExpressionAttributeValues={":one": 1}, ReturnValues="UPDATED_NEW")
        return int(resp["Attributes"]["next_id"])

    def create(self, item: str, quantity: int, idem_key: str | None) -> tuple[dict, bool]:
        if idem_key:
            prior = self.table.get_item(Key={"pk": f"IDEMPOTENCY#{idem_key}"}, ConsistentRead=True).get("Item")
            if prior:
                return self.get(int(prior["order_id"]), consistent=True), False
        order = {"id": self._next_id(), "item": item, "quantity": quantity, "createdAt": _now()}
        puts = [{"Put": {"TableName": self.table.name, "Item": {"pk": f"ORDER#{order['id']}", **order},
                         "ConditionExpression": "attribute_not_exists(pk)"}}]
        if idem_key:
            puts.append({"Put": {"TableName": self.table.name,
                                 "Item": {"pk": f"IDEMPOTENCY#{idem_key}", "order_id": order["id"],
                                          "expires_at": int(time.time()) + 24 * 3600},
                                 "ConditionExpression": "attribute_not_exists(pk)"}})
        for attempt in range(1, self.ATTEMPTS + 1):
            try:
                self.client.transact_write_items(TransactItems=puts)  # the resource's client serialises
                return order, True
            except self.client.exceptions.TransactionCanceledException as e:
                why = [r.get("Code") for r in e.response["CancellationReasons"]]  # one per item, in order
                if idem_key and why[-1] == "ConditionalCheckFailed":  # a concurrent retry won the race
                    prior = self.table.get_item(Key={"pk": f"IDEMPOTENCY#{idem_key}"}, ConsistentRead=True)["Item"]
                    return self.get(int(prior["order_id"]), consistent=True), False
                if "TransactionConflict" not in why or attempt == self.ATTEMPTS:
                    raise  # nothing was written: the client may retry with the same key
            time.sleep(random.uniform(0, 0.05 * 2 ** attempt))  # the other transaction needs milliseconds

    def get(self, oid: int, consistent: bool = False) -> dict | None:
        item = self.table.get_item(Key={"pk": f"ORDER#{oid}"}, ConsistentRead=consistent).get("Item")
        return _plain(item) if item else None

    def all(self) -> list[dict]:
        items, kwargs = [], {"FilterExpression": "begins_with(pk, :p)", "ExpressionAttributeValues": {":p": "ORDER#"}}
        while True:
            page = self.table.scan(**kwargs)
            items += [_plain(i) for i in page["Items"]]
            if "LastEvaluatedKey" not in page:
                return sorted(items, key=lambda o: o["id"])
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _plain(item: dict) -> dict:
    return {"id": int(item["id"]), "item": item["item"], "quantity": int(item["quantity"]),
            "createdAt": item["createdAt"]}


Store = MemoryStore | DynamoStore


def store() -> Store:
    global _store
    if _store is None:
        table = os.environ.get("ORDERS_TABLE")
        _store = DynamoStore(table) if table else MemoryStore()
    return _store


def reset() -> None:
    """Forget the cached store (a new execution environment): used by tests."""
    global _store
    _store = None


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _response(status: int, body: Any, headers: dict | None = None) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json", **(headers or {})},
            "body": json.dumps(body, default=lambda o: int(o) if isinstance(o, Decimal) else str(o)),
            "isBase64Encoded": False}


def parse_event(event: dict) -> tuple[str, str, dict, str]:
    """``(method, path, lower-case headers, body)`` for payload 2.0 (HTTP API) and 1.0 (REST API)."""
    if event.get("version") == "2.0":
        method = event["requestContext"]["http"]["method"]
        path = event.get("rawPath") or event["requestContext"]["http"]["path"]
    else:
        method, path = event["httpMethod"], event["path"]
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        try:
            body = base64.b64decode(body).decode()
        except ValueError:  # not base64, or not UTF-8 text: no JSON either, so validate() answers 400
            body = ""
    return method, path, headers, body


def validate(body: str) -> tuple[dict | None, str | None]:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):  # RecursionError: thousands of nested brackets
        return None, "body is not JSON"
    if not isinstance(data, dict):
        return None, "body must be an object"
    unknown = set(data) - {"item", "quantity"}
    if unknown:
        return None, f"unknown fields: {', '.join(sorted(unknown))}"
    item, qty = data.get("item"), data.get("quantity")
    if not isinstance(item, str) or not 1 <= len(item) <= 100:
        return None, "item must be a string of 1-100 characters"
    if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= 1000:
        return None, "quantity must be an integer 1-1000"
    return {"item": item, "quantity": qty}, None


def _log(context: Any, **fields: Any) -> None:
    rid = getattr(context, "aws_request_id", "-")
    print(json.dumps({"level": "info", "requestId": rid, **fields}, sort_keys=True))


def handler(event: dict, context: Any = None) -> dict:
    method, path, headers, body = parse_event(event)
    _log(context, msg="request", method=method, path=path)
    if path == "/orders" and method == "GET":
        return _response(200, store().all())
    if path == "/orders" and method == "POST":
        data, err = validate(body)
        if err:
            return _response(400, {"error": err})
        order, created = store().create(data["item"], data["quantity"], headers.get("idempotency-key"))
        return _response(201 if created else 200, order, {"location": f"/orders/{order['id']}"})
    m = _ID.match(path)
    if m and method == "GET":
        if not re.fullmatch(r"[0-9]{1,18}", m.group(1)):  # str.isdigit() also takes "²", and int() then fails
            return _response(400, {"error": "id must be a number"})
        order = store().get(int(m.group(1)))
        return _response(200, order) if order else _response(404, {"error": "not found"})
    if path in ("/orders",) or m:
        return _response(405, {"error": "method not allowed"})
    return _response(404, {"error": "no route"})
