"""Unit: the entry points through functions-framework's own Flask app, no server, no Pub/Sub.

Author: Animesh Kumar Dubey
"""

import base64
import json
import sys
from concurrent.futures import Future

import functions_framework
import pytest
from google.api_core.exceptions import NotFound
from google.cloud import pubsub_v1

import gcf_orders
import main
from gcf_lesson import SOURCE, deploy_config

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
    assert http.post("/", data="[" * 100_000, content_type="application/json").status_code == 400
    assert http.get("/").status_code == 405


class FakePublisher:
    """The parts of pubsub_v1.PublisherClient that main.publish uses.

    `down` makes the next publish fail for good, which pauses its key; `slow` leaves it unanswered, as in an
    outage: with ordering on, the client then retries without end and the key is not paused.
    """

    def __init__(self, publisher_options=None):
        self.options, self.sent, self.paused = publisher_options, [], set()
        self.down = self.slow = False

    def topic_path(self, project, topic):
        return f"projects/{project}/topics/{topic}"

    def publish(self, path, data, ordering_key="", **attributes):
        if ordering_key in self.paused:
            raise RuntimeError(f"publishing is paused for {ordering_key}")
        if self.down:
            self.paused.add(ordering_key)  # as the client does: later events of this key would overtake it
        future = Future()
        if self.down:
            future.set_exception(NotFound("no such topic"))
        elif not self.slow:
            self.sent.append((path, json.loads(data), ordering_key, attributes))
            future.set_result("m-1")
        return future

    def resume_publish(self, path, ordering_key):
        if ordering_key not in self.paused:
            raise RuntimeError("Ordering key is not paused.")
        self.paused.discard(ordering_key)


@pytest.fixture
def deployed(monkeypatch):
    """create_order with exactly the variables that deploy/create-order.yaml sets."""
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    for name, value in deploy_config("create-order")["envVars"].items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(pubsub_v1, "PublisherClient", FakePublisher)
    monkeypatch.setattr(main, "_publisher", None)
    return functions_framework.create_app("create_order", str(SOURCE), "http").test_client()


def test_the_event_matches_what_the_pubsub_lesson_subscribes_to(deployed):
    """order-created-worker filters on attributes.type and orders by customer: without them it gets nothing."""
    r = deployed.post("/", json=GOOD, headers={"Idempotency-Key": "key-000020"})
    assert r.status_code == 202
    publisher = sys.modules["main"]._publisher or main._publisher
    (path, event, key, attributes), = publisher.sent
    assert path == "projects/orders-prod/topics/order-created" and key == "c-42"
    assert attributes == {"type": "order.created", "orderId": r.json["id"]} and event["orderId"] == r.json["id"]
    assert publisher.options.enable_message_ordering


def test_a_failed_publish_does_not_block_the_customer(monkeypatch, deployed):
    monkeypatch.setattr(main, "_publisher", FakePublisher())
    with pytest.raises(NotFound):
        main._publisher.down = True
        main.publish({"type": "order.created", "orderId": "o-1", "customerId": "c-42"})
    main._publisher.down = False
    assert main.publish({"type": "order.created", "orderId": "o-1", "customerId": "c-42"}) == "m-1"


def test_a_publish_without_an_answer_is_reported_as_a_timeout(monkeypatch, deployed):
    """The key is not paused then, and resume_publish refuses it: that must not hide what went wrong."""
    monkeypatch.setattr(main, "_publisher", FakePublisher())
    monkeypatch.setattr(main, "PUBLISH_TIMEOUT_S", 0.01, raising=False)
    main._publisher.slow = True
    with pytest.raises(TimeoutError):
        main.publish({"type": "order.created", "orderId": "o-1", "customerId": "c-42"})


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
