"""Regression: the proxy responses for every event fixture, with volatile fields normalised.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path
from types import SimpleNamespace

from testkit import golden

from orders_lambda import handler as fn

EVENTS = Path(__file__).resolve().parents[2] / "events"


def test_responses_for_the_fixture_sequence(monkeypatch):
    monkeypatch.delenv("ORDERS_TABLE", raising=False)
    fn.reset()
    out = []
    for name in ["apigw-http-get-orders.json", "apigw-http-post-order.json", "apigw-http-post-order.json",
                 "apigw-http-post-base64.json", "apigw-http-post-invalid.json", "apigw-http-get-order.json",
                 "apigw-rest-get-orders.json"]:
        r = fn.handler(json.loads((EVENTS / name).read_text()), SimpleNamespace(aws_request_id="r"))
        body = json.loads(r["body"])
        for o in body if isinstance(body, list) else [body]:
            if isinstance(o, dict) and "createdAt" in o:
                o["createdAt"] = "<time>"
        out.append({"event": name, "statusCode": r["statusCode"], "headers": r["headers"], "body": body})
    fn.reset()
    golden(__file__, "responses.json", out)
