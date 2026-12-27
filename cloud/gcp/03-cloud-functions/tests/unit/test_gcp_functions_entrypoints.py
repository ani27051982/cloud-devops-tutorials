"""Unit: the entry points through functions-framework's own Flask app, no server, no Pub/Sub.

Author: Animesh Kumar Dubey
"""

import base64
import json

import functions_framework
import pytest

import gcf_orders
import main
from gcf_lesson import SOURCE

GOOD = {"customerId": "c-42", "lines": [{"sku": "A-1", "qty": 2, "unitPriceCents": 1250}]}


@pytest.fixture
def http(monkeypatch):
    monkeypatch.delenv("ORDERS_TOPIC", raising=False)
    return functions_framework.create_app("create_order", str(SOURCE), "http").test_client()


@pytest.fixture
def events():
    return functions_framework.create_app("on_order_created", str(SOURCE), "cloudevent").test_client()


def test_accepts_an_order(http):
    r = http.post("/", json=GOOD, headers={"Idempotency-Key": "key-000001"})
    assert r.status_code == 202 and r.json["status"] == "ACCEPTED" and r.json["totalCents"] == 2500
    assert r.headers["Location"] == f"/orders/{r.json['id']}"


def test_retry_with_the_same_key_gets_the_same_id(http):
    a = http.post("/", json=GOOD, headers={"Idempotency-Key": "key-000009"}).json["id"]
    b = http.post("/", json=GOOD, headers={"Idempotency-Key": "key-000009"}).json["id"]
    assert a == b


def test_problem_responses(http):
    r = http.post("/", data="{", content_type="application/json")
    assert r.status_code == 400 and r.headers["Content-Type"] == "application/problem+json"
    assert http.get("/").status_code == 405


def push(client, data: bytes, message_id: str):
    envelope = {"message": {"data": base64.b64encode(data).decode(), "messageId": message_id,
                            "attributes": {"orderId": "o-1"}}, "subscription": "projects/p/subscriptions/s"}
    headers = {"ce-specversion": "1.0", "ce-type": "google.cloud.pubsub.topic.v1.messagePublished",
               "ce-source": "//pubsub.googleapis.com/projects/p/topics/order-created", "ce-id": message_id}
    return client.post("/", data=json.dumps(envelope), headers=headers, content_type="application/json")


def test_event_processed_once(events, capsys):
    main.SEEN.clear()
    body = json.dumps({"type": "order.created", "orderId": "o-1"}).encode()
    assert push(events, body, "m-10").status_code == 200
    assert push(events, body, "m-10").status_code == 200
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [x["message"] for x in logs] == ["order.created processed", "order.created duplicate"]


def test_the_event_of_a_retried_post_is_a_duplicate(events, capsys, monkeypatch):
    """A client that retries its POST makes two publishes: one order id, two message ids."""
    reserved = []
    monkeypatch.setattr(gcf_orders, "reserve_stock", reserved.append)
    for message_id in ("m-20", "m-21"):
        event = gcf_orders.created_event(gcf_orders.parse_order(GOOD, "key-000010"))
        assert push(events, json.dumps(event).encode(), message_id).status_code == 200
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [x["message"] for x in logs] == ["order.created processed", "order.created duplicate"]
    assert len(reserved) == 1


def test_malformed_event_is_acknowledged(events, capsys):
    assert push(events, b"garbage", "m-11").status_code == 200
    assert json.loads(capsys.readouterr().out)["severity"] == "WARNING"


def test_transient_failure_returns_an_error_so_pubsub_redelivers(events, monkeypatch):
    def down(event):
        raise gcf_orders.Transient("inventory unavailable")

    monkeypatch.setattr(gcf_orders, "reserve_stock", down)
    body = json.dumps({"type": "order.created", "orderId": "o-2"}).encode()
    assert push(events, body, "m-12").status_code == 500
    monkeypatch.undo()
    assert push(events, body, "m-12").status_code == 200
