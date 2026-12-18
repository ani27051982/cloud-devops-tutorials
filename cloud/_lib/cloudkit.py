"""Emulator helpers for the cloud/ lessons: start an emulator in Docker or use the one CI started.

Author: Animesh Kumar Dubey

Each helper is a context manager that yields the address a client needs. When the
matching environment variable is set (CI starts the emulator as a job service and sets
it), the helper only waits for that emulator to answer. Otherwise it runs the pinned
image with ``testkit.docker_run`` on a free local port and removes it afterwards.

No cloud account and no secret is involved anywhere: the keys below are the public,
documented development keys of Azurite and the Cosmos DB emulator, and Moto accepts
any key.
"""

from __future__ import annotations

import contextlib
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Iterator

import pytest

from testkit import IN_CI, docker_logs, docker_run, need

# Pinned emulator images (the workflows use the same tags; a unit test checks it).
MOTO_IMAGE = "motoserver/moto:5.2.7"
AZURITE_IMAGE = "mcr.microsoft.com/azure-storage/azurite:3.38.0"
COSMOS_IMAGE = "mcr.microsoft.com/cosmosdb/linux/azure-cosmos-emulator:vnext-EN20261123"
SERVICEBUS_IMAGE = "mcr.microsoft.com/azure-messaging/servicebus-emulator:2.0.1"
MSSQL_IMAGE = "mcr.microsoft.com/mssql/server:2022-CU27-ubuntu-22.04"
FUNCTIONS_IMAGE = "mcr.microsoft.com/azure-functions/python:4.1056.250-2-python3.13"
GCLOUD_EMULATORS_IMAGE = "gcr.io/google.com/cloudsdktool/google-cloud-cli:596.0.1-emulators"
FAKE_GCS_IMAGE = "fsouza/fake-gcs-server:1.56.1"

IMAGES = {
    "moto": MOTO_IMAGE,
    "azurite": AZURITE_IMAGE,
    "cosmos": COSMOS_IMAGE,
    "servicebus": SERVICEBUS_IMAGE,
    "mssql": MSSQL_IMAGE,
    "functions": FUNCTIONS_IMAGE,
    "gcloud-emulators": GCLOUD_EMULATORS_IMAGE,
    "fake-gcs": FAKE_GCS_IMAGE,
}

# Public development credentials (documented by Microsoft for every Azurite / emulator install).
AZURITE_ACCOUNT = "devstoreaccount1"
AZURITE_KEY = "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="
COSMOS_EMULATOR_KEY = "C2y6yDjf5/R+ob0N8A7Cgv30VRDJIWEHLM+4QDU5DE2nQ9nDuVTqobD4b8mGGyPMbIZnqyMsEcaGQy67XIw/Jw=="
GCP_PROJECT = "cdt-lessons"
AWS_REGION = "eu-west-1"
AWS_TEST_KEYS = {"aws_access_key_id": "AKIAIOSFODNN7EXAMPLE", "aws_secret_access_key": "moto-accepts-any-secret"}


# ---------------------------------------------------------------------------
# waiting
# ---------------------------------------------------------------------------
def wait_answer(url: str, timeout: float = 120, name: str = "") -> None:
    """Wait until ``url`` answers with any HTTP status (the emulator's server is up)."""
    deadline, last = time.monotonic() + timeout, ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5):
                return
        except urllib.error.HTTPError:
            return
        except (urllib.error.URLError, ConnectionError, OSError) as e:
            last = str(e)
        time.sleep(1)
    logs = docker_logs(name)[-3000:] if name else ""
    raise AssertionError(f"{url} did not answer in {timeout}s (last: {last})\n{logs}")


def wait_tcp(host: str, port: int, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with contextlib.suppress(OSError), socket.create_connection((host, port), timeout=2):
            return
        time.sleep(0.5)
    raise AssertionError(f"{host}:{port} did not accept connections in {timeout}s")


# ---------------------------------------------------------------------------
# AWS: Moto
# ---------------------------------------------------------------------------
@contextlib.contextmanager
def moto(env: dict | None = None, use_ci_service: bool = True) -> Iterator[str]:
    """A Moto server; yields its URL. ``env`` (e.g. INITIAL_NO_AUTH_ACTION_COUNT) forces a fresh one."""
    if use_ci_service and not env and os.environ.get("MOTO_ENDPOINT"):
        url = os.environ["MOTO_ENDPOINT"].rstrip("/")
        wait_answer(url + "/moto-api/")
        yield url
        return
    need("docker")
    with docker_run(MOTO_IMAGE, port=5000, env=env) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_answer(url + "/moto-api/", name=c["name"])
        yield url


def aws_client(service: str, endpoint: str, **keys):
    """A boto3 client for Moto (fixed region, test keys unless others are given)."""
    import boto3
    from botocore.config import Config

    return boto3.client(service, endpoint_url=endpoint, region_name=AWS_REGION, **(keys or AWS_TEST_KEYS),
                        config=Config(signature_version="s3v4", retries={"mode": "standard", "max_attempts": 3}))


# ---------------------------------------------------------------------------
# Azure: Azurite, Cosmos DB emulator, Service Bus emulator
# ---------------------------------------------------------------------------
@contextlib.contextmanager
def azurite() -> Iterator[str]:
    """Azurite's blob endpoint, e.g. http://127.0.0.1:10000/devstoreaccount1."""
    if os.environ.get("AZURITE_BLOB_ENDPOINT"):
        url = os.environ["AZURITE_BLOB_ENDPOINT"].rstrip("/")
        wait_answer(url)
        yield url
        return
    need("docker")
    with docker_run(AZURITE_IMAGE, port=10000,
                    cmd=["azurite-blob", "--blobHost", "0.0.0.0", "--inMemoryPersistence"]) as c:
        url = f"http://127.0.0.1:{c['port']}/{AZURITE_ACCOUNT}"
        wait_answer(url, name=c["name"])
        yield url


def azurite_connection_string(blob_endpoint: str) -> str:
    return (f"DefaultEndpointsProtocol=http;AccountName={AZURITE_ACCOUNT};AccountKey={AZURITE_KEY};"
            f"BlobEndpoint={blob_endpoint};")


@contextlib.contextmanager
def cosmos() -> Iterator[str]:
    """The Cosmos DB emulator's gateway URL (http). Startup takes 15-40 s."""
    if os.environ.get("COSMOS_ENDPOINT"):
        url = os.environ["COSMOS_ENDPOINT"].rstrip("/")
        wait_answer(url + "/", timeout=180)
        yield url
        return
    need("docker")
    with docker_run(COSMOS_IMAGE, port=8081, env={"PROTOCOL": "http", "ENABLE_TELEMETRY": "false",
                                                   "ENABLE_EXPLORER": "false"}) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_answer(url + "/", timeout=180, name=c["name"])
        yield url


def servicebus() -> str:
    """The Service Bus emulator's connection string, or a skip.

    The emulator needs a SQL Server container and accepting two licences, so it is not
    started implicitly: CI runs it in the opt-in ``servicebus`` job and exports
    $SERVICEBUS_CONNECTION_STRING; locally ``make servicebus-up`` in the lesson does the same.
    """
    cs = os.environ.get("SERVICEBUS_CONNECTION_STRING")
    if not cs:
        pytest.skip("Service Bus emulator not running (opt-in: see cloud/azure/04-service-bus/README.md)")
    return cs


# ---------------------------------------------------------------------------
# GCP: gcloud emulators (Pub/Sub, Firestore) and fake-gcs-server
# ---------------------------------------------------------------------------
_GCLOUD = {
    "pubsub": ("PUBSUB_EMULATOR_HOST", 8085,
               ["gcloud", "beta", "emulators", "pubsub", "start", "--host-port=0.0.0.0:8085",
                f"--project={GCP_PROJECT}"]),
    "firestore": ("FIRESTORE_EMULATOR_HOST", 8080,
                  ["gcloud", "emulators", "firestore", "start", "--host-port=0.0.0.0:8080"]),
}


@contextlib.contextmanager
def gcloud_emulator(which: str) -> Iterator[str]:
    """``host:port`` of the Pub/Sub or Firestore emulator (both answer ``GET /`` with Ok)."""
    var, port, cmd = _GCLOUD[which]
    if os.environ.get(var):
        host = os.environ[var]
        wait_answer(f"http://{host}/", timeout=120)
        yield host
        return
    need("docker")
    with docker_run(GCLOUD_EMULATORS_IMAGE, port=port, cmd=cmd) as c:
        host = f"127.0.0.1:{c['port']}"
        wait_answer(f"http://{host}/", timeout=120, name=c["name"])
        yield host


@contextlib.contextmanager
def fake_gcs() -> Iterator[str]:
    """fake-gcs-server over http with the in-memory backend (the one that supports versioning)."""
    if os.environ.get("STORAGE_EMULATOR_HOST"):
        url = os.environ["STORAGE_EMULATOR_HOST"].rstrip("/")
        wait_answer(url + "/storage/v1/b")
        yield url
        return
    need("docker")
    from testkit import free_port

    port = free_port()
    with docker_run(FAKE_GCS_IMAGE, args=["-p", f"127.0.0.1:{port}:{port}"],
                    cmd=["-scheme", "http", "-port", str(port), "-backend", "memory",
                         "-external-url", f"http://127.0.0.1:{port}",
                         "-public-host", f"127.0.0.1:{port}"]) as c:  # path-style /bucket/object (signed URLs)
        url = f"http://127.0.0.1:{port}"
        wait_answer(url + "/storage/v1/b", name=c["name"])
        yield url


def in_ci() -> bool:
    return IN_CI
