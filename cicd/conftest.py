"""pytest setup for the CI/CD section: puts cicd/_lib on sys.path so tests can import cicdkit.

Author: Animesh Kumar Dubey

It also gives the unit tests of the lessons' shell scripts two fixtures:

* ``stub_bin``: a folder put first on PATH where a test writes stand-ins for
  docker, kubectl, sleep and the like (each a small shell script);
* ``fake_orders``: an executable that serves the orders API the scripts call
  (``/healthz/ready``, ``/version``, ``POST /orders``, ``GET /orders/<id>``)
  on ``$PORT``, so a script can be run end to end without Go or a database.
"""

import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "_lib"))

FAKE_ORDERS = '''\
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

STORE = os.environ.get("FAKE_STORE", "memory")
STATE = os.environ.get("FAKE_STATE")  # a JSON file: orders survive a restart, like PostgreSQL
if os.environ.get("FAKE_BROKEN"):
    print("listen: address already in use", file=sys.stderr)
    sys.exit(1)


def load():
    if STATE and os.path.exists(STATE):
        with open(STATE) as f:
            return json.load(f)
    return {}


orders = load()


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body):
        data = json.dumps(body, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/healthz/ready":
            return self.send(200, {"status": "ready"})
        if self.path == "/version":
            return self.send(200, {"version": "dev", "store": STORE})
        if self.path.startswith("/orders/") and self.path[8:] in orders:
            return self.send(200, orders[self.path[8:]])
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        order = {"id": len(orders) + 1, **body, "status": "NEW"}
        if not os.environ.get("FAKE_FORGET"):  # FAKE_FORGET: a service that loses what it stores
            orders[str(order["id"])] = order
        if STATE:
            with open(STATE, "w") as f:
                json.dump(orders, f)
        return self.send(201, order)

    def log_message(self, *args):
        pass


HTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
'''


def write_exe(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class StubBin:
    """A folder of stand-in commands; ``env()`` puts it first on PATH."""

    def __init__(self, root: Path):
        self.dir = root

    def add(self, name: str, script: str) -> Path:
        return write_exe(self.dir / name, "#!/usr/bin/env bash\n" + textwrap.dedent(script))

    def env(self, **extra: str) -> dict:
        return {**os.environ, "PATH": f"{self.dir}{os.pathsep}{os.environ['PATH']}", **extra}


@pytest.fixture
def stub_bin(tmp_path) -> StubBin:
    root = tmp_path / "stub-bin"
    root.mkdir()
    return StubBin(root)


@pytest.fixture
def fake_orders(tmp_path) -> Path:
    return write_exe(tmp_path / "orders", f"#!{sys.executable}\n{FAKE_ORDERS}")
