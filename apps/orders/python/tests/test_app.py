"""Unit tests of the HTTP contract (../../contract.md) against the in-memory store.

Author: Animesh Kumar Dubey
"""

import asyncio
import logging

import pytest
from fastapi.testclient import TestClient

from orders.app import State, create_app
from orders.config import Config
from orders.store import MemoryStore


def client(started: bool = True) -> tuple[TestClient, State]:
    state = State(started=started)
    app = create_app(Config(version="test", greeting="hi"), MemoryStore(), state, logging.getLogger("test"))
    return TestClient(app), state


def test_readiness_follows_startup_and_draining():
    c, state = client(started=False)
    assert c.get("/healthz/ready").json() == {"status": "STARTING"}
    assert c.get("/healthz/ready").status_code == 503
    assert c.get("/healthz/live").status_code == 200
    state.started = True
    assert c.get("/healthz/ready").status_code == 200
    state.draining = True
    r = c.get("/healthz/ready")
    assert (r.status_code, r.json()) == (503, {"status": "DRAINING"})
    assert c.get("/healthz/live").status_code == 200, "draining is not dead"


def test_create_get_list():
    c, _ = client()
    r = c.post("/orders", json={"item": "book", "quantity": 2})
    assert r.status_code == 201 and r.headers["location"] == "/orders/1"
    order = r.json()
    assert (order["id"], order["item"], order["quantity"]) == (1, "book", 2)
    assert order["createdAt"].endswith("Z")
    assert c.get("/orders/1").json() == order
    assert c.get("/orders/99").status_code == 404
    assert c.get("/orders").json() == [order]


@pytest.mark.parametrize("body", ['{}', '{"item":"","quantity":1}', '{"item":"x","quantity":0}',
                                  '{"item":"x","quantity":5000}', 'not json', '{"item":"x","quantity":1,"price":3}',
                                  '{"item":"x","quantity":"2"}', '{"item":"x","quantity":1.5}', '[]',
                                  '{"item":"x","quantity":true}', '{"item":"x","quantity":1} {}', "[" * 60_000,
                                  '{"item":"' + "x" * 101 + '","quantity":1}'])
def test_validation(body):
    c, _ = client()
    assert c.post("/orders", content=body, headers={"Content-Type": "application/json"}).status_code == 400


def test_id_must_be_a_number():
    c, _ = client()
    assert c.get("/orders/abc").status_code == 400
    # digits, but more than 64 bits hold, or a line break after them: not a number either, as in Go and Java
    for bad in ("99999999999999999999", "9" * 5000, "1%0A"):
        assert c.get(f"/orders/{bad}").status_code == 400
        assert c.get(f"/burn?ms={bad}").json()["burnedMs"] == 100


def test_half_a_surrogate_pair_does_not_break_the_list():
    """JSON can spell one (\\ud83d without its second half); it cannot be written as UTF-8."""
    c, _ = client()
    r = c.post("/orders", content=r'{"item":"gift \ud83d","quantity":1}')
    assert r.status_code == 201 and r.json()["item"] == "gift \ufffd"
    assert c.post("/orders", content=r'{"item":"gift \ud83c\udf81","quantity":1}').json()["item"] == "gift \U0001f381"
    assert [o["item"] for o in c.get("/orders").json()] == ["gift \ufffd", "gift \U0001f381"]


def test_a_large_body_is_refused_without_reading_it_all():
    c, _ = client()
    received, answers = [], []

    async def receive():
        received.append(1)
        return {"type": "http.request", "body": b" " * 8192, "more_body": len(received) < 1000}

    async def send(message):
        answers.append(message)

    scope = {"type": "http", "method": "POST", "path": "/orders", "raw_path": b"/orders", "query_string": b"",
             "headers": [], "http_version": "1.1", "scheme": "http", "root_path": ""}
    asyncio.run(c.app(scope, receive, send))
    assert answers[0]["status"] == 400 and len(received) == 9  # stopped at the first chunk past 64 KiB


def test_version_and_metrics():
    c, _ = client()
    v = c.get("/version").json()
    assert {k: v[k] for k in ("service", "language", "version", "greeting", "store")} == {
        "service": "orders", "language": "python", "version": "test", "greeting": "hi", "store": "memory"}
    c.post("/orders", json={"item": "pen", "quantity": 1})
    c.get("/orders/7")
    r = c.get("/metrics")
    assert r.headers["content-type"].startswith("text/plain; version=0.0.4")
    for want in ('orders_http_requests_total{method="POST",route="/orders",status="201"} 1',
                 'orders_http_requests_total{method="GET",route="/orders/{id}",status="404"} 1',
                 "orders_created_total 1", "# TYPE orders_inflight_requests gauge"):
        assert want in r.text, r.text


def test_burn_clamps_duration():
    c, _ = client()
    assert c.get("/burn?ms=5").json()["burnedMs"] == 5
    assert c.get("/burn?ms=-3").json()["burnedMs"] == 100
    assert c.get("/burn?ms=abc").json()["burnedMs"] == 100


def test_config_defaults(monkeypatch):
    monkeypatch.setenv("PORT", "")
    monkeypatch.setenv("SHUTDOWN_GRACE_SECONDS", "bad")
    monkeypatch.setenv("DRAIN_DELAY_SECONDS", "-1")
    c = Config.from_env()
    assert (c.port, c.shutdown_grace, c.drain_delay, c.version) == (8080, 10.0, 0.0, "dev")
    monkeypatch.setenv("STARTUP_DELAY_SECONDS", "1.5")
    assert Config.from_env().startup_delay == 1.5
