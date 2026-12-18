"""Unit tests: the handler on DynamoDB in Moto in-process, the local HTTP adapter, the template loader.

Author: Animesh Kumar Dubey
"""

import io
import json
import runpy
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import boto3
import pytest
from moto import mock_aws

from orders_lambda import handler as fn
from orders_lambda.local_api import serve, to_event
from orders_lambda.template import load
from testkit import free_port

CTX = SimpleNamespace(aws_request_id="req-1", function_name="orders-api")


def post(body, key=None):
    headers = {"content-type": "application/json", **({"Idempotency-Key": key} if key else {})}
    r = fn.handler(to_event("POST", "/orders", headers, json.dumps(body).encode()), CTX)
    return r["statusCode"], json.loads(r["body"])


def get(path):
    r = fn.handler(to_event("GET", path, {}, b""), CTX)
    return r["statusCode"], json.loads(r["body"])


@pytest.fixture
def table(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_DEFAULT_REGION": "eu-west-1", "ORDERS_TABLE": "orders"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    props = load()["Resources"]["OrdersTable"]["Properties"]
    with mock_aws():
        boto3.client("dynamodb").create_table(TableName="orders", BillingMode=props["BillingMode"],
                                              AttributeDefinitions=props["AttributeDefinitions"],
                                              KeySchema=props["KeySchema"])
        fn.reset()
        yield boto3.resource("dynamodb").Table("orders")
        fn.reset()


def test_create_get_and_list_through_dynamodb(table):
    assert isinstance(fn.store(), fn.DynamoStore)
    status, first = post({"item": "book", "quantity": 2})
    assert status == 201 and first["id"] == 1
    assert post({"item": "pen", "quantity": 1})[1]["id"] == 2
    assert get("/orders/1") == (200, first)
    assert get("/orders/99") == (404, {"error": "not found"})
    assert [o["id"] for o in get("/orders")[1]] == [1, 2]
    assert table.get_item(Key={"pk": "COUNTER"})["Item"]["next_id"] == 2


def test_idempotency_key_returns_the_first_order(table):
    status, order = post({"item": "pen", "quantity": 3}, key="retry-1")
    again = post({"item": "pen", "quantity": 3}, key="retry-1")
    assert status == 201 and again == (200, order)
    assert len(get("/orders")[1]) == 1


def test_a_concurrent_retry_that_wins_the_race_is_returned(table):
    """The key appears between the lookup and the transaction: the conditional put is cancelled."""
    post({"item": "pen", "quantity": 3}, key="race")  # the winner (order 1)
    store = fn.store()
    real_get = store.table.get_item
    calls = []

    def first_lookup_misses(**kw):
        calls.append(kw["Key"]["pk"])
        if len(calls) == 1:
            return {}
        return real_get(**kw)

    store.table.get_item = first_lookup_misses
    status, order = post({"item": "pen", "quantity": 3}, key="race")
    assert status == 200 and order["id"] == 1
    assert calls[:2] == ["IDEMPOTENCY#race", "IDEMPOTENCY#race"]


def test_listing_follows_scan_pages(table):
    for i in range(5):
        post({"item": f"i{i}", "quantity": 1})
    store = fn.store()
    real_scan, pages = store.table.scan, []

    def small_pages(**kw):
        page = real_scan(Limit=2, **kw)
        pages.append(page)
        return page

    store.table.scan = small_pages
    assert [o["id"] for o in store.all()] == [1, 2, 3, 4, 5]
    assert len(pages) >= 3


def test_memory_store_is_used_without_a_table(monkeypatch):
    monkeypatch.delenv("ORDERS_TABLE", raising=False)
    fn.reset()
    try:
        assert isinstance(fn.store(), fn.MemoryStore) and fn.store() is fn.store()
    finally:
        fn.reset()


def test_rest_api_payload_1_0_and_base64_bodies(monkeypatch):
    monkeypatch.delenv("ORDERS_TABLE", raising=False)
    fn.reset()
    event = to_event("POST", "/orders", {"Content-Type": "application/octet-stream"}, b'{"item": "a", "quantity": 1}')
    assert event["isBase64Encoded"] is True
    assert fn.handler(event, CTX)["statusCode"] == 201
    rest = {"httpMethod": "GET", "path": "/orders/1", "headers": None, "body": None}
    assert fn.parse_event(rest) == ("GET", "/orders/1", {}, "")
    fn.reset()


def test_local_api_serves_real_http(monkeypatch):
    monkeypatch.delenv("ORDERS_TABLE", raising=False)
    fn.reset()
    port = free_port()
    server = serve(port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{port}"
        req = urllib.request.Request(base + "/orders?x=1", data=b'{"item": "mug", "quantity": 4}', method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.status == 201 and r.headers["location"] == "/orders/1"
            assert json.loads(r.read())["item"] == "mug"
        with urllib.request.urlopen(base + "/orders", timeout=10) as r:
            assert [o["id"] for o in json.loads(r.read())] == [1]
    finally:
        server.shutdown()
        server.server_close()
        fn.reset()


@pytest.mark.filterwarnings("ignore::RuntimeWarning")  # runpy re-runs an imported module
def test_local_api_main_prints_where_it_listens(monkeypatch, capsys):
    port = free_port()
    started = []
    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", lambda self: started.append(self.server_address))
    monkeypatch.setattr(sys, "argv", ["local_api", "--port", str(port)])
    runpy.run_module("orders_lambda.local_api", run_name="__main__")
    assert json.loads(capsys.readouterr().out) == {"msg": "listening", "port": port}
    assert started == [("127.0.0.1", port)]


def test_template_tags_in_every_node_shape(tmp_path):
    t = tmp_path / "t.yaml"
    t.write_text("a: !Ref Table\nb: !GetAtt Fn.Arn\nc: !Sub ['${x}', {x: 1}]\nd: !If {k: v}\n")
    assert load(t) == {"a": {"Ref": "Table"}, "b": {"Fn::GetAtt": ["Fn", "Arn"]},
                       "c": {"Fn::Sub": ["${x}", {"x": 1}]}, "d": {"Fn::If": {"k": "v"}}}
