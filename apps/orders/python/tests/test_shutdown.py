"""SIGTERM drains like the Go version: readiness 503, keep serving, then exit 0 with "shutdown complete".

Author: Animesh Kumar Dubey
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_sigterm_drains_then_exits_zero():
    port = free_port()
    env = {**os.environ, "PORT": str(port), "DRAIN_DELAY_SECONDS": "1", "SHUTDOWN_GRACE_SECONDS": "5"}
    proc = subprocess.Popen([sys.executable, "-m", "orders"], cwd=APP_DIR, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if get(base + "/healthz/ready") == 200:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            raise AssertionError("never ready")
        proc.send_signal(signal.SIGTERM)
        time.sleep(0.3)
        assert get(base + "/healthz/ready") == 503, "readiness must fail while draining"
        assert get(base + "/healthz/live") == 200, "and the service still serves"
        assert proc.wait(15) == 0
    finally:
        proc.kill()
    lines = [json.loads(line) for line in proc.stdout.read().splitlines() if line.startswith("{")]
    messages = [line["msg"] for line in lines]
    assert "shutdown started" in messages and messages[-1] == "shutdown complete", messages
    assert all(line["service"] == "orders" for line in lines)
