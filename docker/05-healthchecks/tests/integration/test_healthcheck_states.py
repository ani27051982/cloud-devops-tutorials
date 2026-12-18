"""Watch the health status move: starting while the app warms up, healthy, unhealthy when Postgres stops.

Author: Animesh Kumar Dubey
"""

import json
import uuid
from pathlib import Path

import pytest

from dockerlib import ORDERS, build, inspect, wait_status
from testkit import docker_logs, docker_run, sh, wait_http

LESSON = Path(__file__).resolve().parents[2]
TAG = "cdt-docker/orders-health:05"
GOLDEN = LESSON / "tests" / "regression" / "golden" / "healthcheck_config.json"
PG = "postgres:17.12"


@pytest.fixture(scope="module")
def image():
    build(TAG, ORDERS / "go", LESSON / "Dockerfile", extra=["--build-context", f"probe-src={LESSON / 'probe'}"])
    return TAG


def test_image_config_matches_the_dockerfile(image):
    hc = inspect(image)["Config"]["Healthcheck"]
    assert {k: hc.get(k) for k in json.loads(GOLDEN.read_text())} == json.loads(GOLDEN.read_text())


def test_slow_start_is_starting_then_healthy_never_unhealthy(image):
    with docker_run(image, port=8080, env={"STARTUP_DELAY_SECONDS": "5"}) as c:
        seen = wait_status(c["name"], "healthy", timeout=60)
        log = inspect(c["name"])["State"]["Health"]["Log"]
    assert seen[0] == "starting" and seen[-1] == "healthy" and "unhealthy" not in seen
    assert any(e["ExitCode"] == 1 and "STARTING" in e["Output"] for e in log), "failures in the start period"


def test_no_healthcheck_flag_turns_it_off(image):
    with docker_run(image, port=8080, args=["--no-healthcheck"]) as c:
        wait_http(f"http://127.0.0.1:{c['port']}/healthz/ready", timeout=30)
        assert "Health" not in inspect(c["name"])["State"]


def test_database_outage_makes_it_unhealthy_and_docker_restarts_nothing(image):
    net = f"cdt-health-{uuid.uuid4().hex[:6]}"
    sh(["docker", "network", "create", net])
    try:
        pg_args = ["--network", net, "--network-alias", "db", "--health-cmd", "pg_isready -U orders -d orders",
                   "--health-interval", "1s", "--health-retries", "30",
                   "--tmpfs", "/var/lib/postgresql/data"]  # no anonymous volume left behind
        pg_env = {"POSTGRES_USER": "orders", "POSTGRES_PASSWORD": "orders", "POSTGRES_DB": "orders"}
        with docker_run(PG, env=pg_env, args=pg_args) as db:
            wait_status(db["name"], "healthy", timeout=90)
            env = {"DATABASE_URL": "postgres://orders:orders@db:5432/orders?sslmode=disable"}
            with docker_run(image, port=8080, env=env, args=["--network", net]) as c:
                wait_status(c["name"], "healthy", timeout=60)
                sh(["docker", "stop", db["name"]])
                seen = wait_status(c["name"], "unhealthy", timeout=60)
                info = inspect(c["name"])
                state = info["State"]
                assert state["Status"] == "running" and info["RestartCount"] == 0, "Docker only reports it"
                assert state["Health"]["FailingStreak"] >= 3
                assert "DB_DOWN" in state["Health"]["Log"][-1]["Output"]
                sh(["docker", "start", db["name"]])
                wait_status(c["name"], "healthy", timeout=90)
                assert seen[-1] == "unhealthy", docker_logs(c["name"])
    finally:
        sh(["docker", "network", "rm", net], check=False)
