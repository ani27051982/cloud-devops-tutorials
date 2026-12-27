"""Unit tests: the handler called as a plain function with API Gateway event fixtures.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from orders_lambda import handler as fn
from orders_lambda.local_api import to_event

EVENTS = Path(__file__).resolve().parents[2] / "events"
CTX = SimpleNamespace(aws_request_id="req-1", function_name="orders-api")


def event(name):
    return json.loads((EVENTS / name).read_text())


@pytest.fixture(autouse=True)
def fresh_store(monkeypatch):
    monkeypatch.delenv("ORDERS_TABLE", raising=False)
    fn.reset()
    yield
    fn.reset()


def call(e):
    r = fn.handler(e, CTX)
    return r["statusCode"], json.loads(r["body"]), r["headers"]


def test_post_then_get_with_http_api_events():
    status, order, headers = call(event("apigw-http-post-order.json"))
    assert status == 201 and order["item"] == "book" and order["quantity"] == 2
    assert headers["location"] == f"/orders/{order['id']}"
    assert call(event("apigw-http-get-order.json"))[1] == order
    assert call(event("apigw-http-get-orders.json"))[1] == [order]


def test_retry_with_the_same_idempotency_key_returns_the_same_order():
    first = call(event("apigw-http-post-order.json"))
    again = call(event("apigw-http-post-order.json"))
    assert (first[0], again[0]) == (201, 200) and first[1] == again[1]
    assert len(call(event("apigw-http-get-orders.json"))[1]) == 1


def test_base64_body_is_decoded():
    status, order, _ = call(event("apigw-http-post-base64.json"))
    assert status == 201 and order["item"] == "pen"


def test_rest_api_payload_v1_is_understood_too():
    call(event("apigw-http-post-order.json"))
    status, orders, _ = call(event("apigw-rest-get-orders.json"))
    assert status == 200 and len(orders) == 1


@pytest.mark.parametrize("body,error", [
    ('{"item":"book","quantity":0,"price":3}', "unknown fields: price"),
    ('{"item":"","quantity":1}', "item must be a string of 1-100 characters"),
    ('{"item":"x","quantity":1001}', "quantity must be an integer 1-1000"),
    ('{"item":"x","quantity":true}', "quantity must be an integer 1-1000"),
    ('{"item":"x","quantity":"2"}', "quantity must be an integer 1-1000"),
    ("[1,2]", "body must be an object"),
    ("not json", "body is not JSON"),
    ("[" * 200_000, "body is not JSON"),
])
def test_validation_follows_the_contract(body, error):
    e = event("apigw-http-post-invalid.json")
    e["body"] = body
    status, out, _ = call(e)
    assert (status, out["error"]) == (400, error)


def test_a_body_that_is_not_utf_8_is_a_bad_request():
    e = event("apigw-http-post-base64.json")
    for body in ("/w==", "not base64"):
        e["body"] = body
        assert call(e)[:2] == (400, {"error": "body is not JSON"})


@pytest.mark.parametrize("raw", ["\u00b2", "\u0663", "9" * 5000, "-1"])
def test_an_id_that_only_looks_like_a_number_is_a_bad_request(raw):
    e = event("apigw-http-get-order.json")
    e["rawPath"] = f"/orders/{raw}"
    assert call(e)[:2] == (400, {"error": "id must be a number"})


def test_missing_bad_id_and_unknown_routes():
    e = event("apigw-http-get-order.json")
    assert call(e)[0] == 404
    e["rawPath"] = "/orders/abc"
    assert call(e)[0] == 400
    e["rawPath"], e["requestContext"]["http"]["method"] = "/orders", "DELETE"
    assert call(e)[0] == 405
    e["rawPath"] = "/admin"
    assert call(e)[0] == 404


def test_the_local_adapter_builds_the_same_shape_as_the_fixtures():
    real = event("apigw-http-post-order.json")
    local = to_event("POST", "/orders?x=1", {"Content-Type": "application/json"}, b'{"item":"a","quantity":1}')
    for key in ("version", "rawPath", "headers", "requestContext", "body", "isBase64Encoded"):
        assert key in local and key in real
    assert set(real["requestContext"]["http"]) == set(local["requestContext"]["http"])
    assert local["rawQueryString"] == "x=1" and local["isBase64Encoded"] is False


def test_logs_are_json_with_the_request_id(capsys):
    call(event("apigw-http-get-orders.json"))
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line == {"level": "info", "method": "GET", "msg": "request", "path": "/orders", "requestId": "req-1"}
