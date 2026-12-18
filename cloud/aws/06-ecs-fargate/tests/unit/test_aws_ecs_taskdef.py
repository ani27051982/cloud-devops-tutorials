"""Unit tests: the task definition and service pass the checker; each rule catches its mistake.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from ecs_lesson import LESSON, load
from ecs_lesson.checks import check_service, check_task_definition, dockerfile_healthcheck
from iam_policy import lint  # lesson 01's linter

TD, SVC, TG = load("orders"), load("service"), load("target-group")


def test_lesson_files_are_clean():
    assert check_task_definition(TD) == []
    assert check_service(SVC, TD, TG) == []


def test_dockerfile_healthcheck_is_the_task_definition_healthcheck():
    assert dockerfile_healthcheck((LESSON / "Dockerfile").read_text()) == TD["containerDefinitions"][0]["healthCheck"]


def test_execution_role_policy_is_least_privilege():
    assert lint(load("execution-role-policy")) == []


def test_probe_and_port_follow_the_orders_contract():
    c = TD["containerDefinitions"][0]
    assert c["portMappings"][0]["containerPort"] == 8080 and TG["HealthCheckPath"] == "/healthz/ready"
    assert c["healthCheck"]["command"] == ["CMD", "/healthcheck"]


def _mutated(path, value):
    td = copy.deepcopy(TD)
    target = td
    for k in path[:-1]:
        target = target[k]
    if value is KeyError:
        target.pop(path[-1])
    else:
        target[path[-1]] = value
    return check_task_definition(td)


C0 = ("containerDefinitions", 0)


@pytest.mark.parametrize("path,value,expected", [
    (("memory",), "3000", "not a Fargate size"),
    (("cpu",), "4096", "not a Fargate size"),
    (("networkMode",), "bridge", "awsvpc"),
    ((*C0, "memory"), 2048, "add up to more than the task's"),
    (("taskRoleArn",), "arn:aws:iam::123456789012:role/orders-task-execution", "must differ"),
    ((*C0, "healthCheck", "command"), ["CMD-SHELL", "curl -f http://localhost:8080/healthz/ready || exit 1"], "distroless"),
    ((*C0, "healthCheck", "interval"), 2, "interval 2 outside 5-300"),
    ((*C0, "healthCheck", "timeout"), 10, "shorter than the interval"),
    ((*C0, "healthCheck"), KeyError, "no container healthCheck"),
    ((*C0, "stopTimeout"), 20, "must exceed drain 10 + grace 15"),
    ((*C0, "stopTimeout"), 300, "at most 120"),
    ((*C0, "image"), "orders:latest", "pin the image tag"),
    ((*C0, "readonlyRootFilesystem"), False, "readonlyRootFilesystem"),
    ((*C0, "user"), "root", "non-root"),
    ((*C0, "logConfiguration", "options", "mode"), "blocking", "non-blocking"),
])
def test_each_rule(path, value, expected):
    problems = _mutated(path, value)
    assert any(expected in p for p in problems), problems


def test_secret_in_plain_environment_is_caught():
    td = copy.deepcopy(TD)
    td["containerDefinitions"][0]["environment"].append({"name": "DATABASE_URL", "value": "postgres://u:p@db/orders"})
    assert any("plain environment" in p for p in check_task_definition(td))


def test_port_env_must_match_the_mapping():
    td = copy.deepcopy(TD)
    td["containerDefinitions"][0]["environment"][0]["value"] = "9090"
    assert any("PORT=9090" in p for p in check_task_definition(td))


@pytest.mark.parametrize("mutate,expected", [
    (lambda s, t: s["deploymentConfiguration"]["deploymentCircuitBreaker"].update(rollback=False), "circuit breaker"),
    (lambda s, t: s["networkConfiguration"]["awsvpcConfiguration"].update(assignPublicIp="ENABLED"), "private subnets"),
    (lambda s, t: s.update(healthCheckGracePeriodSeconds=5), "GracePeriod"),
    (lambda s, t: t.update(HealthCheckPath="/healthz/live"), "readiness"),
    (lambda s, t: t.update(Attributes=[]), "deregistration delay 300 s"),
    (lambda s, t: s["loadBalancers"][0].update(containerPort=9090), "same port"),
])
def test_service_rules(mutate, expected):
    s, t = copy.deepcopy(SVC), copy.deepcopy(TG)
    mutate(s, t)
    assert any(expected in p for p in check_service(s, TD, t)), check_service(s, TD, t)
