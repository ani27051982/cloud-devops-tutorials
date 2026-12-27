"""Send SIGTERM to every variant and measure what happens: drain and exit 0, or SIGKILL after the timeout.

Author: Animesh Kumar Dubey
"""

import threading
import time
import urllib.request
from pathlib import Path

import pytest

from dockerlib import ORDERS, build, orders_image, stop
from testkit import docker_logs, docker_run, sh, wait_http

LESSON = Path(__file__).resolve().parents[2]
TARGETS = ("shell-form", "script-no-exec", "script-exec", "tini", "exec-form")
_built: set[str] = set()


def image(target: str) -> str:
    tag = f"cdt-docker/signals:{target}"
    if tag not in _built:
        build(tag, ORDERS / "go", LESSON / "Dockerfile", target=target)
        _built.add(tag)
    return tag


def processes(name: str) -> list[str]:
    """The container's processes, PID 1 first (docker top lists them in PID order)."""
    return [" ".join(line.split()[1:]) for line in
            sh(["docker", "top", name, "-eo", "pid,args"]).stdout.splitlines()[1:]]


def ready(c: dict) -> str:
    base = f"http://127.0.0.1:{c['port']}"
    try:
        wait_http(base + "/healthz/ready", timeout=90)
    except AssertionError:
        raise AssertionError(docker_logs(c["name"]))
    return base


@pytest.mark.parametrize("target", ["exec-form", "script-exec", "tini"])
def test_sigterm_reaches_the_app_and_it_exits_zero(target):
    with docker_run(image(target), port=8080, env={"DRAIN_DELAY_SECONDS": "1"}) as c:
        ready(c)
        code, took = stop(c["name"], timeout=10)
        logs = docker_logs(c["name"])
    assert code == 0, logs
    assert 1 <= took < 6, f"drain delay 1 s, took {took:.1f} s"
    assert logs.index('"msg":"shutdown started"') < logs.index('"msg":"shutdown complete"')


@pytest.mark.parametrize("target", ["shell-form", "script-no-exec"])
def test_sigterm_is_lost_and_docker_kills_after_the_timeout(target):
    with docker_run(image(target), port=8080) as c:
        ready(c)
        assert processes(c["name"])[0].startswith("/bin/sh"), "the shell is PID 1"
        code, took = stop(c["name"], timeout=3)
        logs = docker_logs(c["name"])
    assert code == 137, "128 + 9: SIGKILL"
    assert took >= 3
    assert "shutdown started" not in logs


def test_pid1_per_variant():
    seen = {}
    for target in TARGETS:
        with docker_run(image(target), port=8080) as c:
            ready(c)
            seen[target] = processes(c["name"])
    assert seen["exec-form"] == ["/orders"]
    assert seen["script-exec"] == ["/orders"], "exec replaced the shell"
    assert seen["tini"] == ["/tini -- /orders", "/orders"]
    assert seen["script-no-exec"] == ["/bin/sh /entrypoint.sh", "/orders"]
    assert seen["shell-form"][0] == "/bin/sh -c /orders 2>&1 | tee /tmp/orders.log"


def test_in_flight_request_finishes_during_the_drain():
    with docker_run(image("exec-form"), port=8080, env={"DRAIN_DELAY_SECONDS": "2"}) as c:
        base = ready(c)
        result = {}

        def slow_request():
            with urllib.request.urlopen(base + "/burn?ms=1500", timeout=10) as r:
                result["status"] = r.status

        t = threading.Thread(target=slow_request)
        t.start()
        time.sleep(0.3)
        sh(["docker", "kill", "--signal", "TERM", c["name"]])
        time.sleep(0.3)
        assert wait_http(base + "/healthz/ready", status=503, timeout=5)[1].strip() == '{"status":"DRAINING"}'
        assert wait_http(base + "/healthz/live", timeout=5)[0] == 200, "draining is not dead"
        t.join(15)
        assert sh(["docker", "wait", c["name"]], timeout=30).stdout.strip() == "0"
    assert result == {"status": 200}


def test_grace_period_too_short_exits_one():
    with docker_run(image("exec-form"), port=8080, env={"SHUTDOWN_GRACE_SECONDS": "1"}) as c:
        base = ready(c)
        def cut_off():
            try:
                urllib.request.urlopen(base + "/burn?ms=2000", timeout=10).read()
            except OSError:
                pass  # the connection is closed when the grace period ends: that is the point

        threading.Thread(target=cut_off, daemon=True).start()
        time.sleep(0.3)
        code, _ = stop(c["name"], timeout=10)
        assert code == 1
        assert "shutdown timed out" in docker_logs(c["name"])


@pytest.mark.parametrize("lang", ["go", "java", "python"])
def test_every_language_drains_and_exits_zero(lang):
    with docker_run(orders_image(lang), port=8080, env={"DRAIN_DELAY_SECONDS": "1"}) as c:
        ready(c)
        code, took = stop(c["name"], timeout=10)
        logs = docker_logs(c["name"])
    assert code == 0, logs
    assert took < 8
    assert "shutdown started" in logs and "shutdown complete" in logs


def test_a_process_without_a_handler_needs_an_init():
    """`sleep` installs no SIGTERM handler: as PID 1 it ignores SIGTERM; under docker's tini it dies at once."""
    results = {}
    for init in ([], ["--init"]):
        with docker_run("busybox:1.37.0", args=init, cmd=["sleep", "300"]) as c:
            time.sleep(0.5)
            results["init" if init else "pid1"] = stop(c["name"], timeout=2)
    assert results["pid1"][0] == 137 and results["pid1"][1] >= 2
    assert results["init"][0] == 143 and results["init"][1] < 2, "128 + 15: SIGTERM's default action"


def test_a_lone_command_in_shell_form_depends_on_the_shell():
    """busybox sh replaces itself with the last command; dash, /bin/sh of Debian images, waits as PID 1."""
    seen = {}
    for name in ("busybox:1.37.0", "python:3.13.18-slim-trixie"):
        with docker_run(name, cmd=["/bin/sh", "-c", "sleep 300"]) as c:
            deadline = time.monotonic() + 10
            while "sleep 300" not in (found := processes(c["name"])) and time.monotonic() < deadline:
                time.sleep(0.1)
            seen[name] = found
    assert seen["busybox:1.37.0"] == ["sleep 300"]
    assert seen["python:3.13.18-slim-trixie"] == ["/bin/sh -c sleep 300", "sleep 300"]
