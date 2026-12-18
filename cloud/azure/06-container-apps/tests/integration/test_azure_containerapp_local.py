"""Integration: the orders image run with the Container App's env, probed as the platform would.

Author: Animesh Kumar Dubey

No Azure: the same container runs in Docker, the YAML's env is passed in (secrets
left out, so the app uses its in-memory store), and the YAML's probes are replayed
against it. Waits are real but short: delays are scaled down where noted.
"""

import dataclasses
import time

import pytest

from aca_lesson import load
from aca_lesson.probes import probes, run
from testkit import ROOT, docker_build, docker_run, need, sh, wait_http

APP = load("containerapp")
C = APP["properties"]["template"]["containers"][0]
PROBES = probes(C)
PORT = int(next(e["value"] for e in C["env"] if e["name"] == "PORT"))


@pytest.fixture(scope="module")
def image():
    need("docker")
    if sh(["docker", "image", "inspect", "orders:dev"], check=False).returncode != 0:
        docker_build("orders:dev", ROOT / "apps" / "orders" / "go")
    return "orders:dev"


def env(**extra):
    """The YAML's plain env values; secretRefs (DATABASE_URL) are resolved by Key Vault in Azure."""
    base = {e["name"]: e["value"] for e in C["env"] if "value" in e}
    return base | {k: str(v) for k, v in extra.items()}


def test_startup_probe_holds_traffic_until_ready(image):
    with docker_run(image, port=PORT, env=env(STARTUP_DELAY_SECONDS=6)) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_http(url + "/healthz/live")
        t0 = time.monotonic()
        passed, attempts, statuses = run(PROBES["Startup"], url)
        took = time.monotonic() - t0
        assert passed and 503 in statuses and statuses[-1] == 200
        assert 4 <= took < PROBES["Startup"].budget and attempts <= PROBES["Startup"].failure_threshold
        assert run(PROBES["Liveness"], url)[:2] == (True, 1)
        assert run(PROBES["Readiness"], url)[:2] == (True, 1)


def test_first_draft_liveness_on_ready_restarts_a_slow_start(image):
    """No startup probe, liveness on /healthz/ready every 1 s: dead after 3 s of warm-up."""
    draft = probes(load("first-draft")["properties"]["template"]["containers"][0])["Liveness"]
    with docker_run(image, port=PORT, env=env(STARTUP_DELAY_SECONDS=20)) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_http(url + "/healthz/live")
        passed, attempts, statuses = run(draft, url)
        assert not passed and attempts == 3 and set(statuses) == {503}


def test_sigterm_fails_readiness_but_not_liveness(image):
    """During the drain the replica leaves the load balancer but is not restarted."""
    fast = {k: dataclasses.replace(p, period=0.5) for k, p in PROBES.items()}
    with docker_run(image, port=PORT, env=env(DRAIN_DELAY_SECONDS=6, SHUTDOWN_GRACE_SECONDS=2)) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_http(url + "/healthz/ready")
        sh(["docker", "kill", "--signal", "TERM", c["name"]])
        time.sleep(0.5)
        ready = run(fast["Readiness"], url)
        live = run(fast["Liveness"], url)
        assert ready[0] is False and set(ready[2]) == {503}
        assert live[0] is True


def test_stops_inside_termination_grace(image):
    grace = APP["properties"]["template"]["terminationGracePeriodSeconds"]
    with docker_run(image, port=PORT, env=env(DRAIN_DELAY_SECONDS=2, SHUTDOWN_GRACE_SECONDS=3)) as c:
        url = f"http://127.0.0.1:{c['port']}"
        wait_http(url + "/healthz/ready")
        t0 = time.monotonic()
        sh(["docker", "stop", "-t", str(grace), c["name"]], timeout=120)
        took = time.monotonic() - t0
        code = sh(["docker", "inspect", c["name"], "--format", "{{.State.ExitCode}}"]).stdout.strip()
        assert code == "0" and 2 <= took < grace

