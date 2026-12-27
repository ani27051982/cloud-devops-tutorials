"""Unit tests: the checker rules the lesson's own files never trip (one broken variant each).

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from ecs_lesson import load
from ecs_lesson.checks import check_service, check_task_definition, dockerfile_healthcheck

TD, SVC, TG = load("orders"), load("service"), load("target-group")


def problems_after(mutate):
    td = copy.deepcopy(TD)
    mutate(td, td["containerDefinitions"][0])
    return check_task_definition(td)


@pytest.mark.parametrize("mutate,expected", [
    (lambda td, c: td.update(requiresCompatibilities=["EC2"]), "requiresCompatibilities must be [FARGATE]"),
    (lambda td, c: td.pop("taskRoleArn"), "set both executionRoleArn"),
    (lambda td, c: td.update(runtimePlatform={}), "runtimePlatform must name the OS"),
    (lambda td, c: c.update(essential=False), "at least one container must be essential"),
    (lambda td, c: c["portMappings"][0].update(hostPort=80), "hostPort == containerPort"),
    (lambda td, c: c["healthCheck"].update(command=["/healthcheck"]), "must start with CMD or CMD-SHELL"),
    (lambda td, c: c.update(secrets=[{"name": "DB", "valueFrom": "plain-text"}]), "secret DB must come from"),
    (lambda td, c: c.update(privileged=True), "privileged is not allowed"),
    (lambda td, c: c.update(logConfiguration={"logDriver": "json-file"}), "awslogs with group, region"),
])
def test_task_definition_rule(mutate, expected):
    found = problems_after(mutate)
    assert any(expected in p for p in found), found


@pytest.mark.parametrize("cpu,memory,valid", [
    ("16384", "122880", True), ("32768", "61440", True), ("32768", "249856", True), ("32768", "65536", False)])
def test_the_largest_fargate_sizes(cpu, memory, valid):
    """32 vCPU takes 60, 120 or 244 GB, nothing in between."""
    found = problems_after(lambda td, c: td.update(cpu=cpu, memory=memory))
    assert any("not a Fargate size" in p for p in found) is not valid


@pytest.mark.parametrize("mutate,expected", [
    (lambda s, t: (s["deploymentConfiguration"].update(minimumHealthyPercent=50), s.update(desiredCount=2)),
     "drops capacity"),
    (lambda s, t: s["networkConfiguration"]["awsvpcConfiguration"].update(subnets=["subnet-a"]), "two subnets"),
    (lambda s, t: t.update(TargetType="instance"), "TargetType ip"),
])
def test_service_rule(mutate, expected):
    s, t = copy.deepcopy(SVC), copy.deepcopy(TG)
    mutate(s, t)
    found = check_service(s, TD, t)
    assert any(expected in p for p in found), found


def test_a_dockerfile_without_healthcheck_has_none():
    assert dockerfile_healthcheck("FROM scratch\nCMD [\"/orders\"]\n") == {}
