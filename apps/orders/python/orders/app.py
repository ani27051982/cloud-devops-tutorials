"""HTTP handlers, probes, metrics and the CPU-burn endpoint (the contract is ../../contract.md).

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import socket
import threading
import time
from collections import Counter

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from .config import Config
from .store import MemoryStore

ROUTES = {"/healthz/live", "/healthz/ready", "/version", "/orders", "/burn", "/metrics"}
ID_RE = re.compile(r"[+-]?[0-9]{1,4000}")
HALF_PAIR = re.compile("[\ud800-\udfff]")  # JSON can spell one half of a surrogate pair; UTF-8 cannot
MAX_BODY = 1 << 16


class State:
    """Readiness flags and counters shared by the handlers, the middleware and the shutdown code."""

    def __init__(self, started: bool = False) -> None:
        self.started = started
        self.draining = False
        self.inflight = 0
        self.served = 0
        self.created = 0
        self.cancelled = 0  # requests cut off when the shutdown grace period ran out
        self.requests: Counter[tuple[str, str, int]] = Counter()
        self.lock = threading.Lock()


def route_of(path: str) -> str:
    """Collapse ids so metrics have a bounded number of label values."""
    if path.startswith("/orders/"):
        return "/orders/{id}"
    return path if path in ROUTES else "other"


class Instrument:
    """Plain ASGI middleware: counts requests by route and status, tracks in-flight requests, logs calls."""

    def __init__(self, app, state: State, log: logging.Logger) -> None:
        self.app, self.state, self.log = app, state, log

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        status = [500]

        async def send_status(message):
            if message["type"] == "http.response.start":
                status[0] = message["status"]
            await send(message)

        with self.state.lock:
            self.state.inflight += 1
        start = time.monotonic()
        try:
            await self.app(scope, receive, send_status)
        except asyncio.CancelledError:
            with self.state.lock:
                self.state.cancelled += 1
            raise
        finally:
            route = route_of(scope["path"])
            with self.state.lock:
                self.state.inflight -= 1
                self.state.served += 1
                self.state.requests[(scope["method"], route, status[0])] += 1
            if not route.startswith("/healthz") and route != "/metrics":
                self.log.info("request", extra={"fields": {
                    "method": scope["method"], "path": scope["path"], "status": status[0],
                    "durationMs": int((time.monotonic() - start) * 1000)}})


def _json(status: int, body) -> JSONResponse:
    return JSONResponse(status_code=status, content=body)


def _bad(message: str) -> JSONResponse:
    return _json(400, {"error": message})


def _number(text: str) -> int | None:
    """The number, or None when it is not one or does not fit into 64 bits (as in Go and Java)."""
    n = int(text) if ID_RE.fullmatch(text) else None
    return n if n is not None and -2**63 <= n < 2**63 else None


async def _read_body(request: Request) -> bytes:
    """The body, but no more than the first chunk past MAX_BODY: enough to refuse it."""
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY:
            break
    return bytes(raw)


def _parse_order(raw: bytes) -> tuple[str, int] | str:
    """Return (item, quantity) or an error message. Unknown fields and wrong types are rejected."""
    if len(raw) > MAX_BODY:
        return 'body must be {"item": string, "quantity": int}'
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return 'body must be {"item": string, "quantity": int}'
    if not isinstance(body, dict) or set(body) - {"item", "quantity"}:
        return 'body must be {"item": string, "quantity": int}'
    item, quantity = body.get("item", ""), body.get("quantity", 0)
    if not isinstance(item, str) or isinstance(quantity, bool) or not isinstance(quantity, int):
        return 'body must be {"item": string, "quantity": int}'
    item = HALF_PAIR.sub("\ufffd", item).strip()
    if not item or len(item) > 100 or not 1 <= quantity <= 1000:
        return "item 1-100 chars, quantity 1-1000"
    return item, quantity


def create_app(cfg: Config, store: MemoryStore, state: State, log: logging.Logger | None = None):
    log = log or logging.getLogger("orders")
    api = FastAPI(title="orders", docs_url=None, redoc_url=None, openapi_url=None)

    @api.get("/healthz/live")
    def live():
        return _json(200, {"status": "UP"})

    @api.get("/healthz/ready")
    def ready():
        if state.draining:
            return _json(503, {"status": "DRAINING"})
        if not state.started:
            return _json(503, {"status": "STARTING"})
        if not store.ping():
            return _json(503, {"status": "DB_DOWN"})
        return _json(200, {"status": "UP"})

    @api.get("/version")
    def version():
        return _json(200, {"service": "orders", "language": "python", "version": cfg.version,
                           "greeting": cfg.greeting, "hostname": socket.gethostname(), "store": store.kind})

    @api.get("/orders")
    def list_orders():
        return _json(200, store.list())

    @api.post("/orders")
    async def create_order(request: Request):
        parsed = _parse_order(await _read_body(request))
        if isinstance(parsed, str):
            return _bad(parsed)
        order = store.create(*parsed)
        with state.lock:
            state.created += 1
        response = _json(201, order)
        response.headers["Location"] = f"/orders/{order['id']}"
        return response

    @api.get("/orders/{order_id}")
    def get_order(order_id: str):
        number = _number(order_id)
        if number is None:
            return _bad("id must be a number")
        order = store.get(number)
        return _json(200, order) if order else _json(404, {"error": "order not found"})

    # A sync handler runs in the thread pool, so a burn does not block the event loop.
    @api.get("/burn")
    def burn(ms: str = ""):
        n = _number(ms) or 100
        n = 100 if n < 1 else min(n, 2000)
        deadline, x = time.monotonic() + n / 1000, 0
        while time.monotonic() < deadline:
            for i in range(10000):
                x ^= i * 31
        return _json(200, {"burnedMs": n, "checksum": x & 1})

    # The Prometheus text format written by hand: no client library, so the format is visible.
    @api.get("/metrics")
    def metrics():
        lines = ["# HELP orders_http_requests_total HTTP requests by method, route and status.",
                 "# TYPE orders_http_requests_total counter"]
        with state.lock:
            for (method, route, status), n in sorted(state.requests.items(), key=lambda kv: (
                    kv[0][0], kv[0][1], str(kv[0][2]))):
                lines.append(f'orders_http_requests_total{{method="{method}",route="{route}",status="{status}"}} {n}')
            created, inflight = state.created, state.inflight
        lines += ["# HELP orders_created_total Orders created since start.",
                  "# TYPE orders_created_total counter", f"orders_created_total {created}",
                  "# HELP orders_inflight_requests Requests being served now.",
                  "# TYPE orders_inflight_requests gauge", f"orders_inflight_requests {inflight}"]
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    return Instrument(api, state, log)
