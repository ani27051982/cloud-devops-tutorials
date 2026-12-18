"""Integration: the orders image under Cloud Run's container contract, in Docker.

Author: Animesh Kumar Dubey

Cloud Run sets $PORT from containerPort (9090 here, not the image's default 8080),
routes traffic once the startup probe passes, and sends SIGKILL 10 seconds after
SIGTERM. The same image runs here with the YAML's env and those rules.
"""

import concurrent.futures
import json
import socket
import time
import urllib.request

import pytest

from run_lesson import container, load
from run_lesson.checks import SIGTERM_GRACE
from run_lesson.probes import run
from testkit import ROOT, docker_build, docker_run, need, sh, wait_http

SVC = load()
C = container(SVC)
PORT = C["ports"][0]["containerPort"]


@pytest.fixture(scope="module")
def image():
    need("docker")
    if sh(["docker", "image", "inspect", "orders:dev"], check=False).returncode != 0:
        docker_build("orders:dev", ROOT / "apps" / "orders" / "go")
    return "orders:dev"


def env(**extra):
    plain = {e["name"]: e["value"] for e in C["env"] if "value" in e}
    return plain | {"PORT": str(PORT)} | {k: str(v) for k, v in extra.items()}  # PORT: what Cloud Run injects


def test_startup_probe_then_liveness_on_the_injected_port(image):
    with docker_run(image, port=PORT, env=env(STARTUP_DELAY_SECONDS=5)) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_http(url + "/healthz/live")
        t0 = time.monotonic()
        passed, seen = run(C["startupProbe"], url)
        assert passed and 503 in seen and 4 <= time.monotonic() - t0 < 60
        assert run(C["livenessProbe"], url) == (True, [200])


def test_image_that_ignores_port_never_starts(image):
    """Without $PORT the app listens on 8080; Cloud Run probes 9090 and gives up."""
    plain = {k: v for k, v in env().items() if k != "PORT"}
    with docker_run(image, port=PORT, env=plain) as c:
        time.sleep(1)
        passed, seen = run(C["startupProbe"] | {"failureThreshold": 3}, f"http://127.0.0.1:{c['port']}", period=0.5)
        assert not passed and set(seen) == {0}


def test_shutdown_fits_inside_the_sigterm_window(image):
    with docker_run(image, port=PORT, env=env()) as c:
        wait_http(f"http://127.0.0.1:{c['port']}/healthz/ready")
        t0 = time.monotonic()
        sh(["docker", "stop", "-t", str(SIGTERM_GRACE), c["name"]], timeout=60)
        took = time.monotonic() - t0
        code = sh(["docker", "inspect", c["name"], "--format", "{{.State.ExitCode}}"]).stdout.strip()
        assert code == "0" and took < SIGTERM_GRACE


def test_first_draft_drain_is_killed(image):
    """The draft drains 10 s and then waits up to 15 s for in-flight requests: SIGKILL lands first."""
    draft = {e["name"]: e["value"] for e in container(load("first-draft"))["env"] if e["name"] != "DATABASE_URL"}
    with docker_run(image, port=PORT, env=draft | {"PORT": str(PORT)}) as c:
        wait_http(f"http://127.0.0.1:{c['port']}/healthz/ready")
        with socket.create_connection(("127.0.0.1", c["port"])) as slow:  # a request still in flight
            slow.sendall(b"POST /orders HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n{")
            t0 = time.monotonic()
            sh(["docker", "stop", "-t", str(SIGTERM_GRACE), c["name"]], timeout=60)
            took = time.monotonic() - t0
        code = sh(["docker", "inspect", c["name"], "--format", "{{.State.ExitCode}}"]).stdout.strip()
        assert code == "137" and took >= SIGTERM_GRACE  # 128 + SIGKILL


def test_one_instance_serves_its_configured_concurrency(image):
    conc = SVC["spec"]["template"]["spec"]["containerConcurrency"]
    with docker_run(image, port=PORT, env=env()) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_http(url + "/healthz/ready")

        def create(i):
            req = urllib.request.Request(url + "/orders", data=json.dumps({"item": f"sku-{i}", "quantity": 1}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status

        with concurrent.futures.ThreadPoolExecutor(max_workers=conc) as pool:
            statuses = list(pool.map(create, range(conc)))
        assert statuses == [201] * conc
