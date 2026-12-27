"""A local stand-in for API Gateway's HTTP API: real HTTP in, payload 2.0 events to the handler.

Author: Animesh Kumar Dubey

``python -m orders_lambda.local_api --port 3000`` serves the handler the way the HTTP API
would call it (no Docker, unlike ``sam local start-api``). Each request becomes an event
with the same shape as ``events/apigw-http-*.json``; the handler's proxy response
becomes the HTTP response. One thread per request, like concurrent Lambda instances
sharing one module (unlike Lambda, which never runs two events in one environment).
"""

from __future__ import annotations

import argparse
import base64
import json
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import handler as fn


def to_event(method: str, raw_path: str, headers: dict, body: bytes, source_ip: str = "127.0.0.1") -> dict:
    parts = urlsplit(raw_path)
    headers = {k.lower(): v for k, v in headers.items()}
    binary = bool(body) and not headers.get("content-type", "").startswith(("application/json", "text/"))
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:  # whatever the content type says, it cannot travel as text
        text, binary = "", True
    rid = uuid.uuid4().hex
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": parts.path,
        "rawQueryString": parts.query,
        "headers": headers,
        "requestContext": {
            "accountId": "123456789012", "apiId": "local", "domainName": "localhost", "requestId": rid,
            "http": {"method": method, "path": parts.path, "protocol": "HTTP/1.1", "sourceIp": source_ip,
                     "userAgent": headers.get("user-agent", "")},
            "stage": "$default", "timeEpoch": int(time.time() * 1000),
        },
        "body": base64.b64encode(body).decode() if binary else text,
        "isBase64Encoded": binary,
    }


class _Handler(BaseHTTPRequestHandler):
    def _serve(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        event = to_event(self.command, self.path, dict(self.headers), self.rfile.read(length) if length else b"",
                         self.client_address[0])
        ctx = SimpleNamespace(aws_request_id=event["requestContext"]["requestId"], function_name="orders-api")
        resp = fn.handler(event, ctx)
        body = resp.get("body", "")
        raw = base64.b64decode(body) if resp.get("isBase64Encoded") else body.encode()
        self.send_response(resp["statusCode"])
        for k, v in resp.get("headers", {}).items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PUT = do_DELETE = _serve

    def log_message(self, *args) -> None:  # the handler logs JSON itself
        pass


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), _Handler)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=3000)
    args = p.parse_args()
    print(json.dumps({"msg": "listening", "port": args.port}))
    serve(args.port).serve_forever()
