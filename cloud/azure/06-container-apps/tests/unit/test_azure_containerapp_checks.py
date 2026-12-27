"""Unit: the Container App checker on the lesson's YAML and on targeted breakages.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from aca_lesson import load
from aca_lesson.checks import check_app, memory_gi


@pytest.fixture
def app():
    return load("containerapp")


def container(app):
    return app["properties"]["template"]["containers"][0]


def probe(app, kind):
    return next(p for p in container(app)["probes"] if p["type"] == kind)


def test_lesson_app_is_clean(app):
    assert check_app(app) == []


def test_first_draft_has_every_problem_class():
    problems = check_app(load("first-draft"))
    assert len(problems) == 15
    for word in ("allowInsecure", "traffic weights", "AcrPull", "keyVaultUrl", "managed identity", "never latest",
                 "Consumption size", "targetPort 80", "plain env", "no Startup", "no Readiness", "/healthz/live",
                 "terminationGracePeriodSeconds", "minReplicas", "no scale rule"):
        assert any(word in p for p in problems), word


@pytest.mark.parametrize("cpu,mem,good", [(0.25, "0.5Gi", True), (0.5, "1Gi", True), (2, "4Gi", True),
                                          (0.5, "2Gi", False), (0.3, "0.6Gi", False), (8, "16Gi", False)])
def test_consumption_sizes(app, cpu, mem, good):
    container(app)["resources"] = {"cpu": cpu, "memory": mem}
    assert (check_app(app) == []) is good


def test_memory_units():
    assert memory_gi("1.5Gi") == 1.5
    with pytest.raises(ValueError):
        memory_gi("1024Mi")


def test_startup_budget_must_cover_slow_start(app):
    probe(app, "Startup")["failureThreshold"] = 10  # 2 s x 10 = 20 s < 30 s
    assert check_app(app) == ["orders: startup probe gives up before 30 s"]


def test_probe_on_wrong_port(app):
    probe(app, "Readiness")["httpGet"]["port"] = 9090
    assert check_app(app) == ["orders: Readiness probe port is not PORT 8080"]


def test_port_env_moves_everything(app):
    c = container(app)
    next(e for e in c["env"] if e["name"] == "PORT")["value"] = "9090"
    assert sum("9090" in p for p in check_app(app)) == 4  # targetPort + three probes


def test_grace_shorter_than_drain(app):
    app["properties"]["template"]["terminationGracePeriodSeconds"] = 20
    assert check_app(app) == ["orders: terminationGracePeriodSeconds 20 < drain 25 s + 5 s margin"]


def test_digest_pin_is_accepted_and_untagged_is_not(app):
    c = container(app)
    c["image"] = "crshop.azurecr.io/orders@sha256:" + "a" * 64
    assert check_app(app) == []
    c["image"] = "crshop.azurecr.io/orders"
    assert check_app(app) == ["orders: pin the image tag or digest, never latest"]


def test_plain_secret_value(app):
    app["properties"]["configuration"]["secrets"] = [{"name": "database-url", "value": "postgres://x"}]
    assert check_app(app) == ["secret database-url: reference Key Vault (keyVaultUrl + identity), do not store the value"]


@pytest.mark.parametrize("name,value,leaks", [
    ("DB_PASSWORD", "hunter2", True), ("PAYMENT_API_KEY", "sk-123", True), ("CONNECTION_STRING", "Server=db;Pwd=x", True),
    ("DATABASE_URL", "postgres://orders:example@db:5432/orders", True),
    ("AZURE_STORAGE_ACCOUNT_URL", "https://stordersexports.blob.core.windows.net", False), ("GREETING", "hello", False)])
def test_secrets_in_plain_env(app, name, value, leaks):
    container(app)["env"].append({"name": name, "value": value})
    assert check_app(app) == ([f"orders: {name} in plain env; use secretRef"] if leaks else [])


def test_max_below_min(app):
    app["properties"]["template"]["scale"]["maxReplicas"] = 1
    assert check_app(app) == ["maxReplicas below minReplicas"]


def test_checker_does_not_mutate(app):
    before = copy.deepcopy(app)
    check_app(app)
    assert app == before
