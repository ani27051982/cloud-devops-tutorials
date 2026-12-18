"""pin.py against a small registry served here (the /v2/<repo>/manifests/<ref> part of the API), and its command line.

Author: Animesh Kumar Dubey

The integration test runs the same commands against a real registry:3 container;
this one checks the requests pin.py sends and what it does with each answer.
"""

import hashlib
import json
import runpy
import sys
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

LESSON = Path(__file__).resolve().parents[2]
SCRIPT = LESSON / "pin.py"
sys.path.insert(0, str(LESSON))
import pin  # noqa: E402

MANIFEST = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                       "manifests": []}).encode()
DIGEST = "sha256:" + hashlib.sha256(MANIFEST).hexdigest()
WRONG = "sha256:" + "0" * 64


class Registry(BaseHTTPRequestHandler):
    """orders:stable and orders@<digest> resolve; orders:nodigest answers without the digest header;
    orders:tampered sends a digest header that does not match the body."""

    seen: list[tuple[str, str, str]] = []

    def answer(self, body: bool):
        Registry.seen.append((self.command, self.path, self.headers.get("Accept", "")))
        ref = self.path.rsplit("/", 1)[-1]
        if ref not in ("stable", DIGEST, "nodigest", "tampered"):
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.oci.image.index.v1+json")
        self.send_header("Content-Length", str(len(MANIFEST)))
        if ref != "nodigest":
            self.send_header("Docker-Content-Digest", WRONG if ref == "tampered" else DIGEST)
        self.end_headers()
        if body:
            self.wfile.write(MANIFEST)

    def do_HEAD(self):
        self.answer(body=False)

    def do_GET(self):
        self.answer(body=True)

    def log_message(self, *args):
        pass


@pytest.fixture
def registry():
    server = HTTPServer(("127.0.0.1", 0), Registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Registry.seen = []
    yield f"127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_digest_is_a_head_request_with_every_manifest_type(registry):
    assert pin.digest(f"{registry}/orders:stable") == DIGEST
    method, path, accept = Registry.seen[0]
    assert (method, path) == ("HEAD", "/v2/orders/manifests/stable")
    assert accept == pin.ACCEPT and "application/vnd.oci.image.index.v1+json" in accept


def test_a_registry_without_the_digest_header(registry):
    with pytest.raises(ValueError, match="registry sent no digest"):
        pin.digest(f"{registry}/orders:nodigest")


def test_pin_keeps_the_tag_and_adds_the_digest(registry):
    assert pin.pin(f"{registry}/orders:stable") == f"{registry}/orders:stable@{DIGEST}"
    assert pin.pin(f"{registry}/orders@{DIGEST}") == f"{registry}/orders@{DIGEST}", "a digest asks for itself"


def test_an_unknown_tag_is_an_http_error(registry):
    with pytest.raises(urllib.error.HTTPError, match="404"):
        pin.digest(f"{registry}/orders:missing")


def test_verify_hashes_the_manifest(registry):
    assert pin.verify(f"{registry}/orders:stable") == DIGEST
    assert pin.verify(f"{registry}/orders@{DIGEST}") == DIGEST
    assert Registry.seen[-1][:2] == ("GET", f"/v2/orders/manifests/{DIGEST}")
    with pytest.raises(ValueError, match=f"manifest hashes to {DIGEST}, expected {WRONG}"):
        pin.verify(f"{registry}/orders:tampered")


def test_manifest_returns_type_body_and_header(registry):
    assert pin.manifest(f"{registry}/orders:stable") == ("application/vnd.oci.image.index.v1+json", MANIFEST, DIGEST)


def test_urls_use_http_only_for_a_local_registry():
    assert pin._url(pin.parse_ref("localhost:5000/orders:1"), "1") == "http://localhost:5000/v2/orders/manifests/1"
    assert pin._url(pin.parse_ref("ghcr.io/org/orders:1"), "1") == "https://ghcr.io/v2/org/orders/manifests/1"


def run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *map(str, argv)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    return done.value.code


@pytest.mark.parametrize("command", ["digest", "pin", "verify"])
def test_registry_commands(registry, monkeypatch, capsys, command):
    assert run(monkeypatch, command, f"{registry}/orders:stable") == 0
    out = capsys.readouterr().out.strip()
    assert out == (f"{registry}/orders:stable@{DIGEST}" if command == "pin" else DIGEST)


def test_parse_command(monkeypatch, capsys):
    assert run(monkeypatch, "parse", "busybox:1.37.0") == 0
    assert capsys.readouterr().out.strip() == str(
        {"registry": "docker.io", "repository": "library/busybox", "tag": "1.37.0", "digest": None})


def test_check_command(tmp_path, monkeypatch, capsys):
    (tmp_path / "Dockerfile").write_text(f"FROM golang:1.27@{DIGEST} AS build\nFROM build\nFROM busybox:1.37.0\n")
    (tmp_path / "compose.yaml").write_text(f"services:\n  db:\n    image: postgres:17.12\n  web:\n    image: web@{DIGEST}\n")
    assert run(monkeypatch, "check", tmp_path) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"{tmp_path / 'Dockerfile'}: busybox:1.37.0", f"{tmp_path / 'compose.yaml'}: postgres:17.12",
        "2 reference(s) pinned by tag only"]
    assert run(monkeypatch, "check", LESSON / "Dockerfile.pinned") == 0
    assert capsys.readouterr().out.endswith("0 reference(s) pinned by tag only\n")


@pytest.mark.parametrize("argv", [[], ["parse"], ["frobnicate", "x"]])
def test_usage(monkeypatch, capsys, argv):
    assert run(monkeypatch, *argv) == 2
    assert "Tags move, digests do not" in capsys.readouterr().out
