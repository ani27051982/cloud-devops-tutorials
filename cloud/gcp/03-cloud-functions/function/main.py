"""Cloud Functions (2nd gen) entry points for orders: an HTTP API and a Pub/Sub event handler.

Author: Animesh Kumar Dubey

Deployed from this folder (Cloud Functions loads main.py). Run locally with:
  functions-framework --source function/main.py --target create_order --port 8080
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import sys

import functions_framework

import gcf_orders
from gcf_orders import Invalid, created_event, handle_created, parse_order, problem

PUBLISH_TIMEOUT_S = 10
_publisher = None  # created once per instance and reused across requests
SEEN: set[str] = set()  # handled order ids of this instance; the README says what a shared store needs


def log(severity: str, message: str, **fields) -> None:
    """Structured log line: Cloud Logging parses JSON on stdout."""
    print(json.dumps({"severity": severity, "message": message, **fields}), file=sys.stdout, flush=True)


def publish(event: dict) -> str | None:
    topic = os.environ.get("ORDERS_TOPIC")
    if not topic:
        log("INFO", "order.created (no topic configured)", event=event)
        return None
    global _publisher
    from google.cloud import pubsub_v1

    if _publisher is None:
        _publisher = pubsub_v1.PublisherClient(
            publisher_options=pubsub_v1.types.PublisherOptions(enable_message_ordering=True))
    path = _publisher.topic_path(os.environ["GOOGLE_CLOUD_PROJECT"], topic)
    key = event["customerId"]  # one customer's events stay in order; subscriptions filter on the type attribute
    future = _publisher.publish(path, json.dumps(event).encode(), ordering_key=key,
                                type=event["type"], orderId=event["orderId"])
    try:
        return future.result(timeout=PUBLISH_TIMEOUT_S)
    except Exception:
        with contextlib.suppress(RuntimeError):  # not paused: no answer yet, and the client is still trying
            _publisher.resume_publish(path, key)  # a failure pauses the key: without this the customer stays blocked
        raise


@functions_framework.http
def create_order(request):
    if request.method != "POST":
        return problem(405, "use POST")
    try:
        order = parse_order(request.get_json(silent=True), request.headers.get("Idempotency-Key"))
    except Invalid as e:
        return problem(400, str(e))
    except RecursionError:
        return problem(400, "body is nested too deeply")
    message_id = publish(created_event(order))
    body = json.dumps({"id": order["id"], "status": "ACCEPTED", "totalCents": order["totalCents"],
                       "messageId": message_id})
    return body, 202, {"Content-Type": "application/json", "Location": f"/orders/{order['id']}"}


@functions_framework.cloud_event
def on_order_created(cloud_event):
    message = (cloud_event.data or {}).get("message", {})
    message_id = message.get("messageId") or cloud_event["id"]
    try:
        payload = base64.b64decode(message.get("data", ""), validate=True)
    except ValueError:
        payload = b"not base64"
    outcome = handle_created(payload, SEEN, gcf_orders.reserve_stock)
    log("WARNING" if outcome == "rejected" else "INFO", f"order.created {outcome}", messageId=message_id)
