"""Bring the stack up with docker compose, create an order, restart and recreate, and read it from Postgres.

Author: Animesh Kumar Dubey

Each run uses its own project name and port, and removes its volume at the end.
"""

import json
import uuid
from pathlib import Path

import pytest

from dockerlib import ORDERS, build, inspect, orders_image
from testkit import free_port, http, sh, wait_http

LESSON = Path(__file__).resolve().parents[2]
GO_TAG = "cdt-docker/orders-go:compose"


@pytest.fixture(scope="module")
def stack():
    build(GO_TAG, ORDERS / "go")  # apps/orders/go/Dockerfile, the image every other section deploys
    project = f"cdt06-{uuid.uuid4().hex[:6]}"
    env = {"ORDERS_IMAGE": GO_TAG, "ORDERS_PORT": str(free_port()), "ORDERS_JAVA_PORT": str(free_port()),
           "ORDERS_PYTHON_PORT": str(free_port()), "ORDERS_JAVA_IMAGE": orders_image("java"),
           "ORDERS_PYTHON_IMAGE": orders_image("python")}
    base = ["docker", "compose", "-p", project, "--env-file", str(LESSON / "env" / "local.env"),
            "-f", str(LESSON / "compose.yaml")]

    def compose(*args, timeout=300):
        return sh([*base, *args], env=env, timeout=timeout)

    try:
        up = compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "180")
        yield {"compose": compose, "url": f"http://127.0.0.1:{env['ORDERS_PORT']}", "env": env,
               "up_log": up.stdout + up.stderr, "project": project}
    finally:
        sh([*base, "--profile", "tools", "--profile", "polyglot", "down", "-v", "--remove-orphans"],
           env=env, check=False, timeout=300)


def container(stack, service: str) -> str:
    return stack["compose"]("ps", "-a", "-q", service).stdout.strip()


def ps(stack) -> list[dict]:
    """docker compose ps as JSON: one object per line in current Compose, an array in older ones."""
    out = stack["compose"]("ps", "-a", "--format", "json").stdout.strip()
    return json.loads(out) if out.startswith("[") else [json.loads(line) for line in out.splitlines()]


def test_orders_started_after_db_was_healthy(stack):
    """Compose prints each step; with condition service_healthy, db is Healthy before orders starts."""
    lines = [line.strip() for line in stack["up_log"].splitlines()]
    db_healthy = next(i for i, line in enumerate(lines) if "-db-1" in line and line.endswith("Healthy"))
    orders_start = next(i for i, line in enumerate(lines) if "-orders-1" in line and line.endswith("Starting"))
    assert db_healthy < orders_start, stack["up_log"]


def test_order_survives_restart_and_recreate(stack):
    url = stack["url"]
    wait_http(url + "/healthz/ready", timeout=60)
    _, version = http("GET", url + "/version")
    assert (version["store"], version["greeting"]) == ("postgres", "hello from compose")
    code, order = http("POST", url + "/orders", {"item": "compose-book", "quantity": 3})
    assert code == 201

    stack["compose"]("restart", "orders")
    wait_http(url + "/healthz/ready", timeout=60)
    assert http("GET", url + f"/orders/{order['id']}")[1]["item"] == "compose-book"

    stack["compose"]("down")  # containers and network go, the named volume stays
    stack["compose"]("up", "-d", "--no-build", "--wait", "--wait-timeout", "180")
    wait_http(url + "/healthz/ready", timeout=60)
    assert http("GET", url + f"/orders/{order['id']}")[1]["item"] == "compose-book"

    rows = stack["compose"]("--profile", "tools", "run", "--rm", "-T", "psql", "-tAc",
                            "select count(*), max(item) from orders").stdout.strip()
    assert rows == "1|compose-book"


def test_orders_stops_gracefully(stack):
    try:
        stack["compose"]("stop", "orders", timeout=120)
        state = inspect(container(stack, "orders"))["State"]
        logs = stack["compose"]("logs", "--no-color", "orders").stdout
    finally:
        stack["compose"]("start", "orders")
    assert state["ExitCode"] == 0 and "shutdown complete" in logs


def test_profiles_add_the_java_and_python_versions(stack):
    stack["compose"]("--profile", "polyglot", "up", "-d", "--no-build", "--wait", "--wait-timeout", "180",
                     "orders-java", "orders-python")
    for lang, port in (("java", stack["env"]["ORDERS_JAVA_PORT"]), ("python", stack["env"]["ORDERS_PYTHON_PORT"])):
        wait_http(f"http://127.0.0.1:{port}/healthz/ready", timeout=90)
        _, version = http("GET", f"http://127.0.0.1:{port}/version")
        assert (version["language"], version["store"], version["greeting"]) == (lang, "memory", "hello from compose")
    assert {"db", "orders", "orders-java", "orders-python"} <= {p["Service"] for p in ps(stack)}
