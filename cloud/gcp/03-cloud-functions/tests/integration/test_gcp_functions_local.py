"""Integration: both functions served by functions-framework, called over HTTP, publishing to the Pub/Sub emulator.

Author: Animesh Kumar Dubey

`functions-framework` is the same server Cloud Functions runs the code in. Each test
starts it as a process on a free port, as `make serve` does, and talks to it over HTTP.
"""

import base64
import contextlib
import json
import os
import subprocess
import sys
import time
import uuid

import pytest
import requests

from gcf_lesson import SOURCE
from testkit import free_port, wait_http

PROJECT = "cdt-lessons"
GOOD = {"customerId": "c-42", "lines": [{"sku": "A-1", "qty": 2, "unitPriceCents": 1250}]}


@contextlib.contextmanager
def serve(target: str, signature: str, env: dict, log_path):
    port = free_port()
    full = {k: v for k, v in os.environ.items() if not k.startswith(("ORDERS_", "PUBSUB_"))} | env
    with open(log_path, "w") as log:
        p = subprocess.Popen([sys.executable, "-m", "functions_framework", "--source", str(SOURCE), "--target", target,
                              "--signature-type", signature, "--port", str(port), "--host", "127.0.0.1"],
                             env=full, stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_http(f"http://127.0.0.1:{port}/", timeout=30, status=None)
            yield f"http://127.0.0.1:{port}"
        finally:
            p.terminate()
            p.wait(timeout=10)


def session():
    s = requests.Session()
    s.trust_env = False  # localhost only, never through a proxy
    return s


@pytest.fixture
def topic(pubsub_emulator_host, monkeypatch):
    monkeypatch.setenv("PUBSUB_EMULATOR_HOST", pubsub_emulator_host)
    from google.cloud import pubsub_v1

    pub, sub = pubsub_v1.PublisherClient(), pubsub_v1.SubscriberClient()
    name = f"order-created-{uuid.uuid4().hex[:8]}"
    t = pub.create_topic(name=pub.topic_path(PROJECT, name)).name
    s = sub.create_subscription(name=sub.subscription_path(PROJECT, name + "-check"), topic=t).name
    yield name, sub, s, pubsub_emulator_host
    sub.delete_subscription(subscription=s)
    pub.delete_topic(topic=t)


def test_http_function_publishes_the_event(topic, tmp_path):
    name, sub, path, host = topic
    env = {"ORDERS_TOPIC": name, "GOOGLE_CLOUD_PROJECT": PROJECT, "PUBSUB_EMULATOR_HOST": host}
    with serve("create_order", "http", env, tmp_path / "http.log") as url:
        r = session().post(url, json=GOOD, headers={"Idempotency-Key": "key-int-0001"}, timeout=20)
        assert r.status_code == 202, (r.text, (tmp_path / "http.log").read_text())
        order = r.json()
        assert order["messageId"]
        got = sub.pull(subscription=path, max_messages=5, timeout=20).received_messages
        assert len(got) == 1
        event = json.loads(got[0].message.data)
        assert event["orderId"] == order["id"]
        assert dict(got[0].message.attributes) == {"type": "order.created", "orderId": order["id"]}
        assert got[0].message.ordering_key == "c-42"
        assert got[0].message.message_id == order["messageId"]


def test_http_function_contract_over_the_wire(tmp_path):
    with serve("create_order", "http", {}, tmp_path / "http.log") as url:
        s = session()
        assert s.get(url, timeout=10).status_code == 405
        bad = s.post(url, data="{", headers={"Content-Type": "application/json"}, timeout=10)
        assert bad.status_code == 400 and bad.headers["Content-Type"] == "application/problem+json"
        a = s.post(url, json=GOOD, headers={"Idempotency-Key": "key-int-0002"}, timeout=10).json()["id"]
        b = s.post(url, json=GOOD, headers={"Idempotency-Key": "key-int-0002"}, timeout=10).json()["id"]
        assert a == b


def logs(path, n, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        lines = [json.loads(x) for x in path.read_text().splitlines() if x.startswith("{")]
        if len(lines) >= n:
            return lines
        time.sleep(0.2)
    raise AssertionError(path.read_text())


def test_event_function_takes_a_pubsub_cloudevent(tmp_path):
    log = tmp_path / "events.log"
    with serve("on_order_created", "cloudevent", {}, log) as url:
        s = session()
        for message_id, data in (("m-1", {"type": "order.created", "orderId": "o-1"}),
                                 ("m-1", {"type": "order.created", "orderId": "o-1"}),
                                 ("m-2", "not json")):
            raw = data if isinstance(data, str) else json.dumps(data)
            envelope = {"message": {"data": base64.b64encode(raw.encode()).decode(), "messageId": message_id},
                        "subscription": "projects/cdt-lessons/subscriptions/order-created-fn"}
            r = s.post(url, json=envelope, timeout=10, headers={
                "ce-specversion": "1.0", "ce-id": message_id, "ce-type": "google.cloud.pubsub.topic.v1.messagePublished",
                "ce-source": "//pubsub.googleapis.com/projects/cdt-lessons/topics/order-created"})
            assert r.status_code == 200
        got = logs(log, 3)
        assert [x["message"] for x in got] == ["order.created processed", "order.created duplicate", "order.created rejected"]


def test_event_function_rejects_a_request_that_is_not_a_cloudevent(tmp_path):
    with serve("on_order_created", "cloudevent", {}, tmp_path / "events.log") as url:
        assert session().post(url, data="plain", timeout=10).status_code == 415  # not a CloudEvent: unsupported media type
