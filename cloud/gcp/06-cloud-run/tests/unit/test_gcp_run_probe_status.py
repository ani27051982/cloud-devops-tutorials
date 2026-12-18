"""Unit: probes.status() reads real HTTP answers: 2xx/3xx, error codes, and nothing listening.

Author: Animesh Kumar Dubey
"""

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from run_lesson.probes import run, status


class _Codes(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(int(self.path.rsplit("/", 1)[-1]))
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def base():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Codes)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_status_of_a_real_server(base):
    assert status(base + "/200", 2) == 200
    assert status(base + "/503", 2) == 503


def test_status_is_zero_when_nothing_listens():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert status(f"http://127.0.0.1:{port}/", 1) == 0


def test_run_with_the_real_status_function(base):
    probe = {"httpGet": {"path": "/204"}, "periodSeconds": 1, "failureThreshold": 2}
    assert run(probe, base, sleep=lambda s: None) == (True, [204])
