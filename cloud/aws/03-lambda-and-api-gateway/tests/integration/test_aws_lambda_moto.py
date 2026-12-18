"""Integration: the handler on real HTTP with DynamoDB in Moto, and the deployment shape in Moto.

Author: Animesh Kumar Dubey

What this does not do: invoke the function inside Lambda. Moto's ``Invoke`` starts a
Docker container per function; this lesson calls the handler in-process instead (the
local adapter builds the same payload 2.0 events API Gateway sends), and checks the
function's and the API's configuration through Moto's Lambda and API Gateway v2 APIs.
"""

import concurrent.futures as cf
import io
import json
import threading
import uuid
import zipfile
from pathlib import Path

import pytest

import cloudkit
from orders_lambda import handler as fn
from orders_lambda.local_api import serve
from orders_lambda.template import load
from testkit import free_port, http

LESSON = Path(__file__).resolve().parents[2]


@pytest.fixture
def api(moto_endpoint, monkeypatch):
    table = f"orders-{uuid.uuid4().hex[:6]}"
    props = load()["Resources"]["OrdersTable"]["Properties"]
    cloudkit.aws_client("dynamodb", moto_endpoint).create_table(
        TableName=table, BillingMode=props["BillingMode"], AttributeDefinitions=props["AttributeDefinitions"],
        KeySchema=props["KeySchema"])
    for k, v in {"ORDERS_TABLE": table, "AWS_ENDPOINT_URL": moto_endpoint, "AWS_DEFAULT_REGION": cloudkit.AWS_REGION,
                 "AWS_ACCESS_KEY_ID": "AKIAIOSFODNN7EXAMPLE", "AWS_SECRET_ACCESS_KEY": "x"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    fn.reset()
    port = free_port()
    server = serve(port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()
    fn.reset()


def test_create_read_list_through_http_and_dynamodb(api):
    status, order = http("POST", api + "/orders", {"item": "book", "quantity": 2})
    assert status == 201 and order["id"] == 1
    assert http("GET", f"{api}/orders/{order['id']}") == (200, order)
    assert http("GET", api + "/orders") == (200, [order])
    assert http("POST", api + "/orders", {"item": "book", "quantity": 2, "x": 1})[0] == 400


def test_concurrent_creates_get_unique_ids_from_the_atomic_counter(api):
    with cf.ThreadPoolExecutor(10) as pool:
        results = list(pool.map(lambda i: http("POST", api + "/orders", {"item": f"i{i}", "quantity": 1}), range(30)))
    ids = sorted(o["id"] for s, o in results if s == 201)
    assert ids == list(range(1, 31))


def test_concurrent_retries_with_one_key_create_one_order(api):
    hdr = {"Idempotency-Key": "client-retry-1"}
    with cf.ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: http("POST", api + "/orders", {"item": "pen", "quantity": 3}, hdr), range(8)))
    assert sorted(s for s, _ in results).count(201) >= 1
    assert len({o["id"] for _, o in results}) == 1
    assert len(http("GET", api + "/orders")[1]) == 1


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((LESSON / "orders_lambda").glob("*.py")):
            z.write(f, f.name)
    return buf.getvalue()


def test_function_and_http_api_as_deployed_in_moto(moto_endpoint):
    t = load()
    g, fp = t["Globals"]["Function"], t["Resources"]["OrdersFunction"]["Properties"]
    iam = cloudkit.aws_client("iam", moto_endpoint)
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                                                     "Action": "sts:AssumeRole"}]}
    role = iam.create_role(RoleName=f"orders-api-{uuid.uuid4().hex[:6]}", AssumeRolePolicyDocument=json.dumps(trust))
    lam = cloudkit.aws_client("lambda", moto_endpoint)
    name = f"orders-api-{uuid.uuid4().hex[:6]}"
    created = lam.create_function(
        FunctionName=name, Runtime=g["Runtime"], Architectures=g["Architectures"], Role=role["Role"]["Arn"],
        Handler=fp["Handler"], Code={"ZipFile": _zip()}, MemorySize=g["MemorySize"], Timeout=g["Timeout"],
        Environment={"Variables": {"ORDERS_TABLE": "orders"}}, TracingConfig={"Mode": g["Tracing"]})
    lam.put_function_concurrency(FunctionName=name, ReservedConcurrentExecutions=fp["ReservedConcurrentExecutions"])
    cfg = lam.get_function_configuration(FunctionName=name)
    assert (cfg["Runtime"], cfg["Handler"], cfg["MemorySize"], cfg["Timeout"]) == ("python3.13", "handler.handler", 512, 10)
    assert cfg["Architectures"] == ["arm64"] and created["CodeSize"] > 1000
    assert lam.get_function_concurrency(FunctionName=name)["ReservedConcurrentExecutions"] == 50

    apigw = cloudkit.aws_client("apigatewayv2", moto_endpoint)
    api_id = apigw.create_api(Name=name, ProtocolType="HTTP")["ApiId"]
    integ = apigw.create_integration(ApiId=api_id, IntegrationType="AWS_PROXY", PayloadFormatVersion="2.0",
                                     IntegrationUri=cfg["FunctionArn"], TimeoutInMillis=12000)["IntegrationId"]
    for ev in fp["Events"].values():
        p = ev["Properties"]
        apigw.create_route(ApiId=api_id, RouteKey=f"{p['Method']} {p['Path']}", Target=f"integrations/{integ}")
    routes = sorted(r["RouteKey"] for r in apigw.get_routes(ApiId=api_id)["Items"])
    assert routes == ["GET /orders", "GET /orders/{id}", "POST /orders"]
    got = apigw.get_integration(ApiId=api_id, IntegrationId=integ)
    assert got["PayloadFormatVersion"] == "2.0" and got["TimeoutInMillis"] == 12000
