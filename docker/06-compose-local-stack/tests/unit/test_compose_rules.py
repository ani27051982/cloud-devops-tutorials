"""Static rules for compose.yaml: start order, health checks, pinned images, local-only ports, no secrets.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import yaml

from dockerlib import is_exact_tag
from testkit import need, sh

LESSON = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((LESSON / "compose.yaml").read_text())
SERVICES = COMPOSE["services"]


def env_file(name: str) -> dict:
    lines = (LESSON / "env" / name).read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_orders_waits_for_a_healthy_database():
    dep = SERVICES["orders"]["depends_on"]["db"]
    assert dep["condition"] == "service_healthy"
    assert dep["restart"] is True
    hc = SERVICES["db"]["healthcheck"]
    assert hc["test"][0] == "CMD-SHELL" and "pg_isready" in hc["test"][1]
    assert "start_period" in hc and "start_interval" in hc


def test_data_lives_in_a_named_volume():
    assert "pgdata:/var/lib/postgresql/data" in SERVICES["db"]["volumes"]
    assert "pgdata" in COMPOSE["volumes"]


def test_third_party_images_are_pinned():
    for name, svc in SERVICES.items():
        if "build" not in svc:
            assert is_exact_tag(svc["image"]), f"{name}: {svc['image']}"


def test_ports_are_published_on_localhost_only():
    for name, svc in SERVICES.items():
        for port in svc.get("ports", []):
            assert port.startswith("127.0.0.1:"), f"{name} would listen on every interface: {port}"


def test_optional_services_have_profiles():
    assert "profiles" not in SERVICES["db"] and "profiles" not in SERVICES["orders"]
    assert SERVICES["psql"]["profiles"] == ["tools"]
    assert SERVICES["orders-java"]["profiles"] == SERVICES["orders-python"]["profiles"] == ["polyglot"]


def test_no_literal_secrets_in_compose_file():
    text = (LESSON / "compose.yaml").read_text()
    assert "orders-local-only" not in text
    for svc in SERVICES.values():
        for key, value in (svc.get("environment") or {}).items():
            if "PASSWORD" in key:
                assert str(value).startswith("${"), key


def test_stop_grace_period_covers_drain_and_grace():
    env = env_file("orders.env")
    needed = float(env["DRAIN_DELAY_SECONDS"]) + float(env["SHUTDOWN_GRACE_SECONDS"])
    assert int(re.fullmatch(r"(\d+)s", SERVICES["orders"]["stop_grace_period"])[1]) > needed


def test_env_files_define_what_compose_needs():
    local = env_file("local.env")
    used = set(re.findall(r"\$\{(\w+)[:?}-]", (LESSON / "compose.yaml").read_text()))
    required = set(re.findall(r"\$\{(\w+):\?", (LESSON / "compose.yaml").read_text()))
    assert required <= set(local)
    assert {"ORDERS_IMAGE", "ORDERS_PORT"} <= used


def test_compose_config_is_valid():
    need("docker")
    sh(["docker", "compose", "--env-file", str(LESSON / "env" / "local.env"), "-f", str(LESSON / "compose.yaml"),
        "--profile", "tools", "--profile", "polyglot", "config", "--quiet"])


def test_make_down_keeps_the_volume():
    need("make")
    down = sh(["make", "-n", "down"], cwd=LESSON).stdout
    assert " down" in down
    assert "--volumes" not in down and " -v" not in down, f"make down must keep the orders: {down}"
