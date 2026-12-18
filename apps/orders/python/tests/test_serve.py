"""The serving side in-process: the JSON log lines, serve() from start to a drained or cut-off shutdown, and main().

Author: Animesh Kumar Dubey

test_shutdown.py runs ``python -m orders`` as a real process; these tests drive the
same code in this process so every branch of it is exercised, including the ones a
healthy process never reaches (the server ending on its own, a grace period that
runs out, a store that is down).
"""

import asyncio
import json
import logging
import os
import signal
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient

import orders.__main__ as entry
from orders.app import MAX_BODY, Instrument, State, create_app
from orders.config import Config
from orders.store import MemoryStore


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str, timeout: float = 5) -> int:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


class Lines(logging.Handler):
    """Keeps every record formatted by the service's JSON formatter."""

    def __init__(self):
        super().__init__()
        self.setFormatter(entry.JsonFormatter("t1"))
        self.lines: list[dict] = []

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


@pytest.fixture
def log():
    logger = logging.getLogger(f"orders-test-{time.monotonic_ns()}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = Lines()
    logger.addHandler(handler)
    logger.lines = handler.lines
    return logger


def test_json_formatter_matches_go_slog():
    record = logging.LogRecord("orders", logging.WARNING, __file__, 1, "careful %s", ("now",), None)
    record.created = 0.0
    record.fields = {"port": 8080}
    line = json.loads(entry.JsonFormatter("1.2.3").format(record))
    assert line == {"time": "1970-01-01T00:00:00Z", "level": "WARN", "msg": "careful now", "service": "orders",
                    "version": "1.2.3", "port": 8080}
    plain = logging.LogRecord("orders", logging.INFO, __file__, 1, "hi", None, None)
    assert json.loads(entry.JsonFormatter("x").format(plain))["level"] == "INFO"


def test_the_server_leaves_signals_to_serve():
    with entry.Server(entry.uvicorn.Config(app=None)).capture_signals() as nothing:
        assert nothing is None


def wait_ready(base: str, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if get(base + "/healthz/ready", timeout=1) == 200:
                return
        except OSError:
            pass
        time.sleep(0.05)
    raise AssertionError("never ready")


def sigterm_when(check, then=None):
    """In a thread: wait for check() to pass, send SIGTERM to this process, then run then()."""
    def run():
        check()
        os.kill(os.getpid(), signal.SIGTERM)
        if then:
            then()
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_serve_drains_and_exits_zero(log):
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    seen = {}

    def during_drain():
        time.sleep(0.2)
        seen["ready"] = get(base + "/healthz/ready")
        seen["live"] = get(base + "/healthz/live")

    state = State()
    cfg = Config(port=port, drain_delay=0.8, shutdown_grace=5, database_url="postgres://ignored")
    thread = sigterm_when(lambda: wait_ready(base), during_drain)
    assert asyncio.run(entry.serve(cfg, state, log)) == 0
    thread.join(5)
    assert seen == {"ready": 503, "live": 200}
    messages = [line["msg"] for line in log.lines]
    assert messages[0] == "DATABASE_URL is set but the Python version keeps orders in memory"
    assert messages[1:3] == ["listening", "ready"] and messages[-1] == "shutdown complete"
    started = next(line for line in log.lines if line["msg"] == "shutdown started")
    assert started["signal"] == "SIGTERM" and started["version"] == "t1"


def test_a_request_cut_off_by_the_grace_period_fails_the_shutdown(log):
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    state = State()

    def long_request():
        try:
            get(base + "/burn?ms=2000", timeout=10)
        except OSError:
            pass

    def start_burn_then_wait():
        wait_ready(base)
        threading.Thread(target=long_request, daemon=True).start()
        deadline = time.monotonic() + 5
        while state.inflight == 0 and time.monotonic() < deadline:
            time.sleep(0.01)

    cfg = Config(port=port, shutdown_grace=0.2)
    sigterm_when(start_burn_then_wait)
    assert asyncio.run(entry.serve(cfg, state, log)) == 1
    timed_out = next(line for line in log.lines if line["msg"] == "shutdown timed out")
    assert timed_out["cancelled"] == state.cancelled >= 1


def test_a_server_that_ends_by_itself_is_a_failure(log, monkeypatch):
    async def ends_at_once(self, sockets=None):
        return None

    monkeypatch.setattr(entry.Server, "serve", ends_at_once)
    assert asyncio.run(entry.serve(Config(port=free_port()), State(), log)) == 1
    assert log.lines[-1]["msg"] == "server failed" and log.lines[-1]["level"] == "ERROR"


def test_main_reads_the_environment_and_logs_json_to_stdout(monkeypatch, capsys):
    port = free_port()
    monkeypatch.setenv("PORT", str(port))
    monkeypatch.setenv("APP_VERSION", "9.9.9")
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    try:
        sigterm_when(lambda: wait_ready(f"http://127.0.0.1:{port}"))
        assert entry.main() == 0
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert {line["version"] for line in lines} == {"9.9.9"}
    assert lines[-1]["msg"] == "shutdown complete"


def test_the_middleware_passes_other_scopes_through():
    calls = []

    async def app(scope, receive, send):
        calls.append(scope["type"])

    state = State()
    asyncio.run(Instrument(app, state, logging.getLogger("t"))({"type": "lifespan"}, None, None))
    assert calls == ["lifespan"] and state.served == 0


def test_readiness_reports_a_store_that_is_down():
    store = MemoryStore()
    store.ping = lambda: False
    c = TestClient(create_app(Config(), store, State(started=True)))
    r = c.get("/healthz/ready")
    assert (r.status_code, r.json()) == (503, {"status": "DB_DOWN"})


def test_a_body_over_64_kib_is_rejected():
    c = TestClient(create_app(Config(), MemoryStore(), State(started=True)))
    r = c.post("/orders", content=b'{"item": "' + b"x" * MAX_BODY + b'", "quantity": 1}')
    assert (r.status_code, r.json()) == (400, {"error": 'body must be {"item": string, "quantity": int}'})
