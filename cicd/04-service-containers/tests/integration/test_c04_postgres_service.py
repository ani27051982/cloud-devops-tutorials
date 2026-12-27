"""Integration test for the service-containers lesson: the workflow's services block, run with docker on this machine.

Author: Animesh Kumar Dubey

The commands come from services_to_docker.py, so the image, env and health-check
options are exactly the workflow's. Then, like the runner, the test waits for the
health check, and runs the same db-smoke.sh as the workflow's step:

* on-runner: the binary on this machine, DATABASE_URL on localhost and the published port;
* in-container: the binary in a golang container on the job network, DATABASE_URL on "postgres:5432".
"""

import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest

import cicdkit
from testkit import free_port, need

LESSON = Path(__file__).resolve().parents[2]
APP = LESSON.parents[1] / "apps" / "orders" / "go"
WF = cicdkit.load_workflow(LESSON / "workflows" / "integration-db.yml")
s2d = cicdkit.load_module(LESSON / "scripts" / "services_to_docker.py")
SMOKE = LESSON / "scripts" / "db-smoke.sh"


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run([need("docker"), *args], text=True, capture_output=True, check=check, timeout=300)


def pull_or_skip(image: str) -> None:
    if docker("image", "inspect", image, check=False).returncode == 0:
        return
    if docker("pull", image, check=False).returncode != 0:
        if os.environ.get("CI"):
            pytest.fail(f"cannot pull {image}")
        pytest.skip(f"cannot pull {image} here")


def wait_healthy(name: str, timeout: float = 90) -> float:
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        state = json.loads(docker("inspect", "--format", "{{json .State.Health}}", name).stdout)
        if state and state["Status"] == "healthy":
            return time.monotonic() - start
        time.sleep(1)
    raise AssertionError(f"{name} never became healthy: {docker('logs', name, check=False).stdout[-2000:]}")


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    out = tmp_path_factory.mktemp("bin") / "orders"
    env = {**os.environ, "CGO_ENABLED": "0"}
    subprocess.run([need("go"), "build", "-o", str(out), "."], cwd=APP, env=env, check=True, timeout=600)
    return out


def start_services(job_id: str, host_ports: dict | None = None, extra: tuple[str, ...] = ()) -> dict:
    pull_or_skip("postgres:17.12")
    prefix = f"c04-{job_id}-{uuid.uuid4().hex[:6]}"
    p = s2d.plan(WF["jobs"][job_id], prefix=prefix, host_ports=host_ports)
    subprocess.run(p["network"], check=True, capture_output=True)
    for svc in p["services"]:
        subprocess.run([*svc["argv"][:-1], *extra, svc["argv"][-1]], check=True, capture_output=True, text=True)
    p["prefix"] = prefix
    return p


def stop_services(p: dict) -> None:
    for svc in p["services"]:
        docker("rm", "-f", f"{p['prefix']}-{svc['id']}", check=False)
    docker("network", "rm", f"{p['prefix']}-net", check=False)


def test_on_runner(binary):
    port = str(free_port())
    p = start_services("on-runner", {"5432": port})
    try:
        name = f"{p['prefix']}-postgres"
        wait_healthy(name)
        url = WF["jobs"]["on-runner"]["env"]["DATABASE_URL"].replace("localhost:5432", f"localhost:{port}")
        env = {"PATH": os.environ["PATH"], "DATABASE_URL": url, "PORT": str(free_port()), "PG_CONTAINER": name}
        out = subprocess.run([str(SMOKE), str(binary)], env=env, text=True, capture_output=True, timeout=120)
        assert out.returncode == 0, out.stdout + out.stderr
        assert "survived a restart (store=postgres)" in out.stdout
        assert "psql in the service container counts 1 order(s)" in out.stdout
    finally:
        stop_services(p)


def test_healthy_means_the_database_answers_over_the_network(tmp_path):
    """On its first start the image runs its setup on a server that listens on the Unix socket only.

    A slow setup script keeps that server up for longer than the first health check.
    """
    setup = tmp_path / "setup"
    setup.mkdir()
    (setup / "slow.sh").write_text("sleep 8\n")
    setup.chmod(0o755)
    p = start_services("in-container", extra=("--volume", f"{setup}:/docker-entrypoint-initdb.d:ro"))
    try:
        name = f"{p['prefix']}-postgres"
        wait_healthy(name)
        query = docker("exec", name, "psql", WF["jobs"]["on-runner"]["env"]["DATABASE_URL"], "-tAc", "SELECT 1", check=False)
        assert query.returncode == 0 and query.stdout.strip() == "1", query.stderr
    finally:
        stop_services(p)


def test_in_container(binary):
    image = WF["jobs"]["in-container"]["container"]["image"]
    pull_or_skip(image)
    p = start_services("in-container")
    try:
        wait_healthy(f"{p['prefix']}-postgres")
        url = WF["jobs"]["in-container"]["env"]["DATABASE_URL"]
        out = docker("run", "--rm", "--network", f"{p['prefix']}-net", "--env", f"DATABASE_URL={url}",
                     "--volume", f"{binary}:/usr/local/bin/orders:ro", "--volume", f"{SMOKE}:/smoke.sh:ro",
                     image, "bash", "/smoke.sh", "/usr/local/bin/orders", check=False)
        assert out.returncode == 0, out.stdout + out.stderr
        assert "survived a restart (store=postgres)" in out.stdout
    finally:
        stop_services(p)


def test_wrong_url_is_reported(binary):
    env = {"PATH": os.environ["PATH"], "PORT": str(free_port())}
    out = subprocess.run([str(SMOKE), str(binary)], env=env, text=True, capture_output=True, timeout=30)
    assert out.returncode != 0 and "DATABASE_URL must point at the PostgreSQL service" in out.stderr
