"""Integration: the app in the real Functions host (Docker), with Azurite for queues and blobs.

Author: Animesh Kumar Dubey

The host loads function_app.py the way Azure does (the Python worker indexes the
decorators), so this is where binding mistakes show up: the first run of this test
found that the worker rejects a ``str | None`` annotation on a binding.

Keys: the host is told to keep its keys in files (``AzureWebJobsSecretStorageType=files``)
and the test mounts a host.json with a throwaway master key, generated per run.
"""

import base64
import json
import os
import secrets
import tempfile
import time
import uuid

import pytest
import requests
from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient
from azure.storage.queue import QueueClient

import cloudkit
from orders_fn import LESSON, logic
from testkit import docker_build, docker_logs, docker_run, free_port, need, sh

IMAGE = "orders-func:dev"


def connection_string(host: str, blob: int, queue: int, table: int) -> str:
    return (f"DefaultEndpointsProtocol=http;AccountName={cloudkit.AZURITE_ACCOUNT};AccountKey={cloudkit.AZURITE_KEY};"
            f"BlobEndpoint=http://{host}:{blob}/{cloudkit.AZURITE_ACCOUNT};"
            f"QueueEndpoint=http://{host}:{queue}/{cloudkit.AZURITE_ACCOUNT};"
            f"TableEndpoint=http://{host}:{table}/{cloudkit.AZURITE_ACCOUNT};")


@pytest.fixture(scope="module")
def host():
    need("docker")
    docker_build(IMAGE, LESSON)
    net = f"cdt-fn-{uuid.uuid4().hex[:6]}"
    sh(["docker", "network", "create", net])
    ports = {p: free_port() for p in (10000, 10001, 10002)}
    publish = [x for p, hp in ports.items() for x in ("-p", f"127.0.0.1:{hp}:{p}")]
    keydir = tempfile.mkdtemp(prefix="fn-keys-")
    os.chmod(keydir, 0o777)  # the host writes function keys next to host.json
    master = secrets.token_urlsafe(24)
    with open(os.path.join(keydir, "host.json"), "w") as f:
        json.dump({"masterKey": {"name": "master", "value": master, "encrypted": False},
                   "functionKeys": [], "systemKeys": []}, f)
    try:
        with docker_run(cloudkit.AZURITE_IMAGE, args=["--network", net, "--network-alias", "azurite", *publish],
                        cmd=["azurite", "--blobHost", "0.0.0.0", "--queueHost", "0.0.0.0", "--tableHost", "0.0.0.0",
                             "--inMemoryPersistence",
                             # azure-storage-queue 12.18 sends a newer API version than Azurite 3.38's
                             # queue service knows; the calls used here are unchanged across versions
                             "--skipApiVersionCheck"]):
            cloudkit.wait_tcp("127.0.0.1", ports[10001])
            env = {"AzureWebJobsStorage": connection_string("azurite", 10000, 10001, 10002),
                   "AzureWebJobsSecretStorageType": "files",
                   # host.json settings can be overridden per environment; retries faster here
                   "AzureFunctionsJobHost__extensions__queues__visibilityTimeout": "00:00:01"}
            with docker_run(IMAGE, port=80, env=env,
                            args=["--network", net, "-v", f"{keydir}:/azure-functions-host/Secrets"]) as fn:
                base = f"http://127.0.0.1:{fn['port']}"
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    try:
                        if requests.get(f"{base}/admin/host/status", headers={"x-functions-key": master},
                                        timeout=3).json().get("state") == "Running":
                            break
                    except (requests.RequestException, ValueError):
                        pass
                    time.sleep(2)
                else:
                    pytest.fail("Functions host did not start:\n" + docker_logs(fn["name"])[-4000:])
                local = connection_string("127.0.0.1", ports[10000], ports[10001], ports[10002])
                yield {"base": base, "key": master, "storage": local, "name": fn["name"]}
    finally:
        sh(["docker", "network", "rm", net], check=False)


def api(host, method, path, **kw):
    headers = {"x-functions-key": host["key"], **kw.pop("headers", {})}
    return requests.request(method, host["base"] + path, headers=headers, timeout=10, **kw)


def wait_for_order(host, oid, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = api(host, "GET", f"/api/orders/{oid}")
        # The blob output binding can create the blob a moment before its content lands,
        # so a 200 with an empty body means "not yet", not "broken".
        if r.status_code == 200 and r.content.strip():
            return r.json()
        time.sleep(0.5)
    pytest.fail(f"order {oid} never appeared:\n" + docker_logs(host["name"])[-3000:])


def test_the_host_indexed_all_four_functions(host):
    names = {f["name"] for f in api(host, "GET", "/admin/functions").json()}
    assert names == {"create_order", "store_order", "get_order", "nightly_report"}


def test_calls_without_a_key_are_refused(host):
    assert requests.get(f"{host['base']}/api/orders/x", timeout=10).status_code == 401


def test_post_goes_through_the_queue_into_a_blob(host):
    r = api(host, "POST", "/api/orders", json={"item": "book", "quantity": 2})
    assert r.status_code == 202
    oid = r.json()["id"]
    assert r.headers["Location"] == f"/api/orders/{oid}"
    doc = wait_for_order(host, oid)
    assert doc["item"] == "book" and doc["status"] == "NEW"


def test_a_retry_with_the_same_key_is_the_same_order(host):
    key = f"k-{uuid.uuid4().hex}"
    ids = {api(host, "POST", "/api/orders", json={"item": "pen", "quantity": 1},
               headers={"Idempotency-Key": key}).json()["id"] for _ in range(3)}
    assert ids == {logic.order_id(key)}
    wait_for_order(host, logic.order_id(key))
    svc = BlobServiceClient.from_connection_string(host["storage"])
    assert [b.name for b in svc.get_container_client("orders").list_blobs(name_starts_with=logic.order_id(key))] == [
        f"{logic.order_id(key)}.json"]


def test_validation_errors_are_400(host):
    r = api(host, "POST", "/api/orders", json={"item": "book", "quantity": True})
    assert r.status_code == 400 and "quantity" in r.json()["error"]
    assert api(host, "GET", "/api/orders/does-not-exist").status_code == 404


def test_a_poison_message_ends_in_the_poison_queue(host):
    """The queue extension reads base64 messages; after maxDequeueCount (5) failures it moves them."""
    bad = json.dumps({"type": "order.cancelled", "marker": uuid.uuid4().hex})
    events = QueueClient.from_connection_string(host["storage"], "order-events")
    try:
        events.create_queue()
    except ResourceExistsError:
        pass
    events.send_message(base64.b64encode(bad.encode()).decode())
    poison = QueueClient.from_connection_string(host["storage"], "order-events-poison")
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            bodies = [base64.b64decode(m.content).decode() for m in poison.peek_messages(max_messages=32)]
        except Exception:  # the poison queue is created on the first poison message
            bodies = []
        if bad in bodies:
            return
        time.sleep(2)
    pytest.fail("message never reached order-events-poison:\n" + docker_logs(host["name"])[-3000:])
