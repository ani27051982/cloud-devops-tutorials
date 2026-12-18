"""Run the orders images read-only, without capabilities, as non-root, and check what that really means.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

from dockerlib import ORDERS, build, history, orders_image, run_once
from testkit import docker_logs, docker_run, http, sh, wait_http

LESSON = Path(__file__).resolve().parents[2]
PY03, JAVA03 = "cdt-docker/orders-python:03", "cdt-docker/orders-java:03"
_built: set[str] = set()


def flags() -> list[str]:
    return [x.strip() for x in (LESSON / "hardened.flags").read_text().splitlines()
            if x.strip() and not x.startswith("#")]


def image(name: str) -> str:
    if name in ("go", "java", "python"):
        return orders_image(name)
    tag, lang = {"python-03": (PY03, "python"), "java-03": (JAVA03, "java")}[name]
    if tag not in _built:
        build(tag, ORDERS / lang, LESSON / lang / "Dockerfile")
        _built.add(tag)
    return tag


UIDS = {"go": "65532", "java": "65532", "python": "65532", "python-03": "10001", "java-03": "65532"}


@pytest.mark.parametrize("name", list(UIDS))
def test_hardened_container_serves_as_non_root(name):
    with docker_run(image(name), port=8080, args=flags()) as c:
        base = f"http://127.0.0.1:{c['port']}"
        try:
            wait_http(base + "/healthz/ready", timeout=90)
        except AssertionError:
            raise AssertionError(docker_logs(c["name"]))
        assert http("POST", base + "/orders", {"item": "pen", "quantity": 1})[0] == 201
        top = sh(["docker", "top", c["name"], "-eo", "pid,uid,args"]).stdout.splitlines()[1:]
        assert top and all(line.split()[1] == UIDS[name] for line in top), top


def test_java_needs_a_writable_tmp():
    no_tmp = [f for f in flags() if not f.startswith("--tmpfs")]
    with docker_run(orders_image("java"), port=8080, args=no_tmp) as c:
        for _ in range(120):
            state = sh(["docker", "inspect", "-f", "{{.State.Status}} {{.State.ExitCode}}", c["name"]]).stdout.split()
            if state[0] == "exited":
                break
            sh(["sleep", "0.5"])
        assert state == ["exited", "1"], state
        assert "Unable to create tempDir" in docker_logs(c["name"])


def test_python_image_user_and_capabilities():
    out = run_once(image("python-03"), args=["--entrypoint", "id"])
    assert out.stdout.strip() == "uid=10001(app) gid=10001(app) groups=10001(app)"
    status = "import re;print(re.search(r'CapEff:\\s+(\\w+)', open('/proc/self/status').read())[1])"
    dropped = run_once(image("python-03"), args=["--cap-drop=ALL", "--entrypoint", "python"], cmd=["-c", status])
    root = run_once(image("python-03"), args=["--user=0", "--entrypoint", "python"], cmd=["-c", status])
    assert int(dropped.stdout.strip(), 16) == 0
    assert int(root.stdout.strip(), 16) != 0, "root with Docker's default capabilities"


def test_python_code_cannot_be_rewritten():
    write = "open('/app/orders/app.py','a').write('x')"
    plain = run_once(image("python-03"), args=["--entrypoint", "python"], cmd=["-c", write])
    root_ro = run_once(image("python-03"), args=["--read-only", "--user=0", "--entrypoint", "python"],
                       cmd=["-c", write])
    assert "PermissionError" in plain.stderr, "the code belongs to root, the app runs as 10001"
    assert "Read-only file system" in root_ro.stderr, "read-only stops even root"


def test_setuid_binaries_are_gone():
    find = ["-c", "find / -xdev -perm /6000 -type f"]
    stock = run_once("python:3.13.18-slim-trixie", args=["--entrypoint", "sh"], cmd=find)
    hardened = run_once(image("python-03"), args=["--entrypoint", "sh", "--user=0"], cmd=find)
    assert "/usr/bin/su" in stock.stdout.split()
    assert hardened.stdout.split() == []


@pytest.mark.parametrize("name", ["go", "java", "java-03"])
def test_distroless_has_no_shell(name):
    for shell in ("/bin/sh", "/bin/bash", "/busybox/sh"):
        assert run_once(image(name), args=["--entrypoint", shell], cmd=["-c", "id"]).returncode != 0


def test_jlink_runtime_is_smaller_than_distroless_java():
    jlink = sum(r["Size"] for r in history(image("java")))
    distroless = sum(r["Size"] for r in history(image("java-03")))
    assert distroless > 1.5 * jlink, (distroless, jlink)
