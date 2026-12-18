"""Unit tests for cloudkit: waiting for emulators, the CI-service and Docker paths of each fixture.

Author: Animesh Kumar Dubey

A small local HTTP server stands in for every emulator, and ``docker_run`` is replaced by
a recorder, so each helper is checked for the image, port and command it would start and
for the address it yields, without Docker.
"""

import contextlib
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import cloudkit
import testkit

EMULATOR_VARS = ("MOTO_ENDPOINT", "AZURITE_BLOB_ENDPOINT", "COSMOS_ENDPOINT", "PUBSUB_EMULATOR_HOST",
                 "FIRESTORE_EMULATOR_HOST", "STORAGE_EMULATOR_HOST", "SERVICEBUS_CONNECTION_STRING")


class _Answer(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server's naming)
        self.server.paths.append(self.path)
        self.send_response(404 if self.path.endswith("/missing") else 200)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def emulator():
    """An HTTP server on a free port that records the paths it was asked for."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Answer)
    server.paths = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def no_ci_services(monkeypatch):
    for var in EMULATOR_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def fake_docker(monkeypatch, emulator, no_ci_services):
    """Replace ``docker_run``: record what would start, yield the local server's port."""
    started = []

    @contextlib.contextmanager
    def docker_run(image, port=None, env=None, cmd=None, args=None):
        started.append({"image": image, "port": port, "env": env, "cmd": cmd, "args": args})
        yield {"name": "emu-1", "port": emulator.server_address[1]}

    monkeypatch.setattr(cloudkit, "need", lambda tool: "/usr/bin/" + tool)
    monkeypatch.setattr(cloudkit, "docker_run", docker_run)
    return started


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_wait_answer_accepts_any_http_status(emulator):
    port = emulator.server_address[1]
    cloudkit.wait_answer(f"http://127.0.0.1:{port}/ok", timeout=5)
    cloudkit.wait_answer(f"http://127.0.0.1:{port}/missing", timeout=5)  # a 404 still means "up"
    assert emulator.paths == ["/ok", "/missing"]


def test_wait_answer_times_out_with_the_container_logs(monkeypatch):
    monkeypatch.setattr(cloudkit, "docker_logs", lambda name: f"logs of {name}")
    with pytest.raises(AssertionError, match=r"did not answer in 0.1s(.|\n)*logs of emu-9"):
        cloudkit.wait_answer(f"http://127.0.0.1:{closed_port()}/", timeout=0.1, name="emu-9")
    with pytest.raises(AssertionError, match="last: "):
        cloudkit.wait_answer(f"http://127.0.0.1:{closed_port()}/", timeout=0.1)


def test_wait_tcp(emulator):
    cloudkit.wait_tcp("127.0.0.1", emulator.server_address[1], timeout=5)
    with pytest.raises(AssertionError, match="did not accept connections"):
        cloudkit.wait_tcp("127.0.0.1", closed_port(), timeout=0.1)


def test_ci_services_are_used_as_they_are(monkeypatch, emulator):
    base = f"http://127.0.0.1:{emulator.server_address[1]}"
    host = f"127.0.0.1:{emulator.server_address[1]}"
    monkeypatch.setattr(cloudkit, "docker_run", None)  # must not be called
    for var, value in {"MOTO_ENDPOINT": base + "/", "AZURITE_BLOB_ENDPOINT": base + "/devstoreaccount1/",
                       "COSMOS_ENDPOINT": base, "PUBSUB_EMULATOR_HOST": host, "FIRESTORE_EMULATOR_HOST": host,
                       "STORAGE_EMULATOR_HOST": base + "/"}.items():
        monkeypatch.setenv(var, value)
    with cloudkit.moto() as url:
        assert url == base
    with cloudkit.azurite() as url:
        assert url == base + "/devstoreaccount1"
    with cloudkit.cosmos() as url:
        assert url == base
    for which in ("pubsub", "firestore"):
        with cloudkit.gcloud_emulator(which) as h:
            assert h == host
    with cloudkit.fake_gcs() as url:
        assert url == base
    assert emulator.paths == ["/moto-api/", "/devstoreaccount1", "/", "/", "/", "/storage/v1/b"]


def test_moto_in_docker(fake_docker, emulator):
    with cloudkit.moto() as url:
        assert url == f"http://127.0.0.1:{emulator.server_address[1]}"
    with cloudkit.moto(env={"INITIAL_NO_AUTH_ACTION_COUNT": "3"}):
        pass
    assert [(s["image"], s["port"], s["env"]) for s in fake_docker] == [
        (cloudkit.MOTO_IMAGE, 5000, None), (cloudkit.MOTO_IMAGE, 5000, {"INITIAL_NO_AUTH_ACTION_COUNT": "3"})]


def test_env_forces_a_fresh_moto_even_in_ci(fake_docker, monkeypatch):
    monkeypatch.setenv("MOTO_ENDPOINT", "http://127.0.0.1:1")
    with cloudkit.moto(env={"X": "1"}):
        pass
    with cloudkit.moto(use_ci_service=False):
        pass
    assert len(fake_docker) == 2


def test_azure_emulators_in_docker(fake_docker, emulator):
    port = emulator.server_address[1]
    with cloudkit.azurite() as url:
        assert url == f"http://127.0.0.1:{port}/{cloudkit.AZURITE_ACCOUNT}"
    with cloudkit.cosmos() as url:
        assert url == f"http://127.0.0.1:{port}"
    assert fake_docker[0]["image"] == cloudkit.AZURITE_IMAGE and fake_docker[0]["cmd"][0] == "azurite-blob"
    assert fake_docker[1]["image"] == cloudkit.COSMOS_IMAGE and fake_docker[1]["env"]["PROTOCOL"] == "http"


def test_gcp_emulators_in_docker(fake_docker, emulator, monkeypatch):
    port = emulator.server_address[1]
    with cloudkit.gcloud_emulator("pubsub") as host:
        assert host == f"127.0.0.1:{port}"
    with cloudkit.gcloud_emulator("firestore"):
        pass
    monkeypatch.setattr(testkit, "free_port", lambda: port)
    with cloudkit.fake_gcs() as url:
        assert url == f"http://127.0.0.1:{port}"
    pubsub, firestore, gcs = fake_docker
    assert pubsub["port"] == 8085 and "pubsub" in pubsub["cmd"] and f"--project={cloudkit.GCP_PROJECT}" in pubsub["cmd"]
    assert firestore["port"] == 8080 and "firestore" in firestore["cmd"]
    assert gcs["image"] == cloudkit.FAKE_GCS_IMAGE and gcs["args"] == ["-p", f"127.0.0.1:{port}:{port}"]
    assert gcs["cmd"][gcs["cmd"].index("-backend") + 1] == "memory"


def test_servicebus_is_opt_in(monkeypatch, no_ci_services):
    with pytest.raises(pytest.skip.Exception, match="opt-in"):
        cloudkit.servicebus()
    monkeypatch.setenv("SERVICEBUS_CONNECTION_STRING", "Endpoint=sb://localhost;")
    assert cloudkit.servicebus() == "Endpoint=sb://localhost;"


def test_connection_string_client_and_ci_flag():
    cs = cloudkit.azurite_connection_string("http://127.0.0.1:10000/devstoreaccount1")
    assert cs.startswith("DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;")
    assert cs.endswith("BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;")
    assert cloudkit.in_ci() is testkit.IN_CI
    assert set(cloudkit.IMAGES.values()) >= {cloudkit.MOTO_IMAGE, cloudkit.FAKE_GCS_IMAGE}


def test_aws_client_points_at_the_endpoint():
    pytest.importorskip("boto3")
    c = cloudkit.aws_client("s3", "http://127.0.0.1:5000")
    assert c.meta.endpoint_url == "http://127.0.0.1:5000" and c.meta.region_name == cloudkit.AWS_REGION
    assert c.meta.config.signature_version == "s3v4"
