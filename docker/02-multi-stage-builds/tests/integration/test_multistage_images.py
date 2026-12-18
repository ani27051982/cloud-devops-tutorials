"""Build the three orders images and prove the multi-stage claims: size budgets, layers, the contract.

Author: Animesh Kumar Dubey

Sizes are the sum of the uncompressed layer sizes from `docker history`, so the
numbers are the same with the classic and the containerd image store.
"""

from pathlib import Path

import pytest

from dockerlib import IMAGES, ORDERS, build, history, orders_image, run_once
from testkit import docker_logs, docker_run, http, wait_http

LESSON = Path(__file__).resolve().parents[2]
BUDGET_MB = {"go": 25, "java": 140, "python": 180}


def size_mb(tag: str) -> float:
    return sum(r["Size"] for r in history(tag)) / 1_000_000


@pytest.mark.parametrize("lang", ["go", "java", "python"])
def test_image_is_under_its_size_budget(lang):
    tag = orders_image(lang)
    assert size_mb(tag) < BUDGET_MB[lang], f"{tag} is {size_mb(tag):.1f} MB"


def test_single_stage_go_image_is_fifty_times_bigger():
    single = build("cdt-docker/orders-go:single", ORDERS / "go", LESSON / "go" / "Dockerfile.single-stage")
    assert single
    ratio = size_mb("cdt-docker/orders-go:single") / size_mb(orders_image("go"))
    assert ratio > 50, f"single-stage / multi-stage = {ratio:.0f}"


@pytest.mark.parametrize("lang", ["go", "java", "python"])
def test_image_serves_the_contract(lang):
    with docker_run(orders_image(lang), port=8080, env={"GREETING": "from-docker"}) as c:
        base = f"http://127.0.0.1:{c['port']}"
        try:
            wait_http(base + "/healthz/ready", timeout=90)
        except AssertionError:
            raise AssertionError(docker_logs(c["name"]))
        code, order = http("POST", base + "/orders", {"item": "book", "quantity": 2})
        assert code == 201 and order["item"] == "book"
        assert http("GET", base + f"/orders/{order['id']}")[0] == 200
        code, version = http("GET", base + "/version")
        assert (version["language"], version["greeting"]) == (lang, "from-docker")
        _, metrics = http("GET", base + "/metrics")
        assert "orders_created_total 1" in metrics


def test_java_code_layer_is_tiny_and_dependencies_layer_is_not():
    rows = {r["CreatedBy"].split(" # ")[0]: r["Size"] for r in history(orders_image("java"))}
    assert rows["COPY /out/application/ ./"] < 1_000_000
    assert rows["COPY /out/dependencies/ ./"] > 15_000_000


def test_python_code_layer_is_tiny_and_venv_layer_is_not():
    rows = {r["CreatedBy"].split(" # ")[0]: r["Size"] for r in history(orders_image("python"))}
    assert rows["COPY orders/ ./orders/"] < 200_000
    assert rows["COPY /opt/venv /opt/venv"] > 10_000_000


def test_jlink_runtime_has_only_the_needed_modules():
    out = run_once(orders_image("java"), args=["--entrypoint", "/opt/jre/bin/java"], cmd=["--list-modules"])
    modules = {line.split("@")[0] for line in out.stdout.split()}
    assert "java.base" in modules and "jdk.unsupported" in modules
    assert "jdk.compiler" not in modules and "jdk.jshell" not in modules, "no development tools in the runtime"
    assert len(modules) < 30, sorted(modules)


def test_go_runtime_has_no_shell():
    out = run_once(orders_image("go"), args=["--entrypoint", "/bin/sh"], cmd=["-c", "true"])
    assert out.returncode != 0


def test_tags_match_the_section_convention():
    assert IMAGES == {lang: f"cdt-docker/orders-{lang}:02" for lang in ("go", "java", "python")}
